"""woden-mcp tests: protocol round-trip, whitelist size, no order imports, error results. Offline."""

import ast
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys

import pytest

from woden_mcp import server, tools

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"
PKG = SRC / "woden_mcp"
FORBIDDEN_SEGMENTS = {"orders", "previews", "login", "oauth", "api", "gate_order", "gate_pitch"}


def _state_dir(tmp_path, asof=None, brief_text="# brief\nhello\n"):
    state = tmp_path / "state"
    state.mkdir()
    asof = asof or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (state / "portfolio_state.json").write_text(json.dumps({"asOf": asof, "accountId": "****1744", "accountValue": 100.0}))
    (state / "brief.md").write_text(brief_text)
    return tmp_path


def _session(workspace, messages, extra_env=None):
    """Run the real server as a subprocess. Send messages, close stdin, return the reply lines as dicts."""
    env = {**os.environ, "PYTHONPATH": str(SRC), "WODEN_WORKSPACE": str(workspace), **(extra_env or {})}
    payload = "".join(json.dumps(m) + "\n" for m in messages)
    done = subprocess.run([sys.executable, "-m", "woden_mcp.server"], input=payload, capture_output=True,
                          text=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()], done.stderr


def _rpc(i, method, params=None):
    return {"jsonrpc": "2.0", "id": i, "method": method, **({"params": params} if params is not None else {})}


# ---------- protocol ----------

def test_protocol_round_trip_with_subprocess(tmp_path):
    ws = _state_dir(tmp_path)
    replies, stderr = _session(ws, [
        _rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _rpc(2, "ping"),
        _rpc(3, "tools/list"),
        _rpc(4, "tools/call", {"name": "portfolio_state", "arguments": {}}),
        _rpc(5, "tools/call", {"name": "brief", "arguments": {}}),
        _rpc(6, "no/such/method"),
        _rpc(7, "tools/call", {"name": "place_order", "arguments": {}}),
    ])
    by_id = {r["id"]: r for r in replies}
    assert len(replies) == 7  # the notification got no reply
    assert by_id[1]["result"]["protocolVersion"] == "2025-06-18"
    assert by_id[1]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert by_id[2]["result"] == {}
    names = {t["name"] for t in by_id[3]["result"]["tools"]}
    assert {"portfolio_state", "macro", "quote", "brief", "register_active"} <= names
    state = by_id[4]["result"]
    assert state["isError"] is False
    body = json.loads(state["content"][0]["text"])
    assert body["source"] == "portfolio_state.json" and body["stale"] is False and body["data"]["accountValue"] == 100.0
    assert json.loads(by_id[5]["result"]["content"][0]["text"])["data"].startswith("# brief")
    assert by_id[6]["error"]["code"] == -32601
    assert by_id[7]["result"]["isError"] is True  # unknown tool: error result, server stays up
    assert "started" in stderr


def test_bad_json_line_gets_parse_error_and_session_goes_on(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(SRC), "WODEN_WORKSPACE": str(tmp_path)}
    done = subprocess.run([sys.executable, "-m", "woden_mcp.server"], input="not json\n" + json.dumps(_rpc(1, "ping")) + "\n",
                          capture_output=True, text=True, env=env, timeout=60)
    replies = [json.loads(line) for line in done.stdout.splitlines()]
    assert {r.get("error", {}).get("code") for r in replies} >= {-32700}
    assert any(r.get("id") == 1 and r["result"] == {} for r in replies)


def test_initialize_falls_back_to_a_supported_version():
    reply = server.handle(_rpc(1, "initialize", {"protocolVersion": "1999-01-01"}))
    assert reply["result"]["protocolVersion"] in server.SUPPORTED


# ---------- whitelist and safety ----------

def test_whitelist_is_at_most_eleven_and_all_read_only():
    assert 1 <= len(tools.TOOLS) <= 11  # 9 + market_now + ticker_now (lane v2-L2)
    assert "bottom_pack" in tools.TOOLS
    listing = [t.listing() for t in tools.TOOLS.values()]
    assert all(t["annotations"]["readOnlyHint"] is True and t["annotations"]["destructiveHint"] is False for t in listing)
    bad = [n for n in tools.TOOLS if any(w in n for w in ("order", "place", "preview", "cancel", "login", "write", "store"))]
    assert bad == []


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            yield base
            for alias in node.names:
                yield f"{base}.{alias.name}"
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "import_module" or \
                isinstance(node, ast.Call) and getattr(node.func, "id", "") in {"__import__", "import_module"}:
            yield "<dynamic import>"


def test_no_order_preview_login_import_anywhere_under_woden_mcp():
    files = sorted(PKG.rglob("*.py"))
    assert files, "package not found"
    seen = [(f.name, name) for f in files for name in _imports(f)]
    assert not [s for s in seen if s[1] == "<dynamic import>"]
    assert not [s for s in seen if s[1].split(".")[0] == "woden_etrade"], seen
    assert not [s for s in seen if FORBIDDEN_SEGMENTS & set(s[1].replace("..", ".").split("."))], seen


def test_importing_the_server_loads_no_woden_etrade_module():
    code = "import sys, woden_mcp.server; bad=[m for m in sys.modules if m.startswith('woden_etrade')]; print(bad); sys.exit(1 if bad else 0)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONPATH": str(SRC)})
    assert done.returncode == 0, done.stdout + done.stderr


# ---------- error results ----------

@pytest.mark.parametrize("code, error", [
    ("import sys; sys.stderr.write('boom'); sys.exit(3)", "command_failed"),
    ("pass", "empty_output"),
    ("print('plain text')", "bad_output"),
])
def test_failing_command_returns_an_error_result(monkeypatch, code, error):
    monkeypatch.setattr(tools, "_woden_data", lambda *a: tools.run_command([sys.executable, "-c", code]))
    text, is_error = tools.call("macro", {})
    body = json.loads(text)
    assert is_error is True and body["ok"] is False and body["error"] == error
    if error == "command_failed":
        assert body["exitCode"] == 3 and body["stderr"] == "boom"


def test_timeout_returns_an_error_result(monkeypatch):
    monkeypatch.setattr(tools, "_woden_data", lambda *a: tools.run_command([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5))
    text, is_error = tools.call("macro", {})
    assert is_error is True and json.loads(text)["error"] == "timeout"


def test_partial_data_exit_10_is_an_error_but_keeps_the_envelope(monkeypatch):
    code = "import sys; print('{\"ok\":false,\"complete\":false,\"asOf\":\"x\"}'); sys.exit(10)"
    monkeypatch.setattr(tools, "_woden_data", lambda *a: tools.run_command([sys.executable, "-c", code]))
    text, is_error = tools.call("macro", {})
    body = json.loads(text)
    assert is_error is True and body["exitCode"] == 10 and '"complete":false' in body["stdout"]


def test_success_passes_the_command_json_through_unchanged(monkeypatch):
    envelope = '{"ok":true,"command":"macro","asOf":"2026-11-06T10:00:00-05:00","data":{"vix":{"asOf":"a","basis":"live"}},"warnings":[]}'
    monkeypatch.setattr(tools, "_woden_data", lambda *a: tools.run_command([sys.executable, "-c", f"print({envelope!r})"]))
    text, is_error = tools.call("macro", {})
    assert is_error is False and text == envelope


# ---------- arguments: no way to reach a write flag ----------

def test_arguments_are_validated_and_cannot_add_flags(monkeypatch):
    seen = []
    monkeypatch.setattr(tools, "_woden_data", lambda *a: seen.append(a) or "{}")
    assert tools.call("quote", {"symbols": ["aapl", "BRK.B"]}) == ("{}", False)
    assert seen[-1] == ("quote", "AAPL", "BRK.B")
    for name, args in [("quote", {"symbols": ["AAPL", "--store-db"]}), ("quote", {"symbols": "AAPL; rm -rf"}),
                       ("company_news", {"symbol": "-h"}), ("company_news", {"symbol": "BE", "days": 99}),
                       ("sec_filings", {"store_db": "x.db"}), ("sec_filings", {"form4_codes": "P;S"}),
                       ("econ_calendar", {"from": "tomorrow"}), ("macro", {"x": 1})]:
        before = len(seen)
        text, is_error = tools.call(name, args)
        assert is_error is True and json.loads(text)["error"] == "usage", (name, args)
        assert len(seen) == before  # nothing ran
    tools.call("sec_filings", {"symbols": ["BE"], "days": 3})
    assert seen[-1] == ("sec-filings", "--symbols", "BE", "--days", "3")
    assert not any("--store-db" in part or "--workspace" in part for call in seen for part in call)


def test_bottom_pack_never_records_or_refreshes(monkeypatch):
    seen = []
    monkeypatch.setattr(tools, "_woden_data", lambda *a, ok_codes=(0,): seen.append((a[0], ok_codes)) or "{}")
    assert tools.call("bottom_pack", {})[1] is False
    assert seen == [("bottom-pack", (0, 10))]
    for args in ({"record": True}, {"refresh_breadth": 400}, {"db": "x"}):
        assert tools.call("bottom_pack", args)[1] is True
    assert len(seen) == 1


def test_bottom_pack_partial_exit_10_keeps_the_rows(monkeypatch):
    code = "import sys; print('{\"ok\": false, \"data\": {\"indexes\": []}, \"error\": \"partial_data\"}'); sys.exit(10)"
    assert tools.run_command([sys.executable, "-c", code], ok_codes=(0, 10)).startswith('{"ok"')
    with pytest.raises(tools.ToolError):
        tools.run_command([sys.executable, "-c", code])


def test_every_tool_command_name_exists_in_woden_data(monkeypatch):
    from woden_data import cli
    commands, _ = cli.discover()
    seen = []
    monkeypatch.setattr(tools, "_woden_data", lambda *a, **k: seen.append(a[0]) or "{}")
    for name, args in [("macro", {}), ("quote", {"symbols": ["AAPL"]}), ("company_news", {"symbol": "BE"}),
                       ("sec_filings", {}), ("econ_calendar", {}), ("bottom_pack", {})]:
        assert tools.call(name, args)[1] is False
    assert len(seen) == 6 and all(c in commands for c in seen), (seen, sorted(commands))


# ---------- file tools and stale ----------

def test_portfolio_state_marks_old_data_stale_and_missing_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "WORKSPACE", tmp_path)
    text, is_error = tools.call("portfolio_state", {})
    assert is_error is True and json.loads(text)["error"] == "missing_file"
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)).isoformat(timespec="seconds")
    _state_dir(tmp_path, asof=old)
    body = json.loads(tools.call("portfolio_state", {})[0])
    assert body["stale"] is True and body["ageSec"] >= 7000 and body["asOf"]


def test_register_active_runs_the_script_and_wraps_the_result(tmp_path, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "memory_register.py").write_text("import sys, json; print(json.dumps({'argv': sys.argv[1:]}))")
    monkeypatch.setattr(tools, "SCRIPTS", scripts)
    monkeypatch.setattr(tools, "WORKSPACE", _state_dir(tmp_path))
    body = json.loads(tools.call("register_active", {"sym": "be"})[0])
    assert body["data"]["argv"] == ["list-active", "--json", "--sym", "BE"]
    assert body["source"] and "asOf" in body and "stale" in body
    monkeypatch.setattr(tools, "SCRIPTS", tmp_path / "nowhere")
    assert tools.call("register_active", {})[1] is True
