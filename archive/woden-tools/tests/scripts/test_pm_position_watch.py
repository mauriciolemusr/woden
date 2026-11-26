"""position_watch.py (lane pm, A11 G part): SHARES holdings, horizon_vs_vehicle_ok, verdict-on-change, --new-holding.
Offline: the data calls are patched; the CLI parts run as a subprocess on scratch dirs."""
import datetime as dt
import importlib.util
import json
import subprocess
import sys

import pytest

from _woden_scripts import need

NOW = dt.datetime(2026, 11, 6, 10, 0)
PORT = {"asOf": "2026-11-06T10:00:00-06:00", "stock": {"positions": [{"symbol": "MNST", "quantity": 2.0, "marketValue": 120.0}]}}
OPT = {"symbol": "GME", "right": "Call", "strike": 25, "expiry": "2026-12-18", "qty": 6, "watch": True, "cost": 2.3,
       "company": "GameStop", "peers": [], "news_keywords": ["gme"],
       "thesis": "He expects a strong fiscal Q4 (reports ~3/2027, after this expiry)."}
SHARES = {"symbol": "MNST", "vehicle": "SHARES", "qty": 2, "cost": 50, "watch": True, "peers": [],
          "news_keywords": ["mnst"], "thesis": "t"}


@pytest.fixture
def pw(tmp_path, monkeypatch):
    path = need("position_watch.py")
    monkeypatch.setattr(sys, "argv", ["position_watch.py"])
    spec = importlib.util.spec_from_file_location("position_watch_under_test", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.now, m.today, m.mins, m.weekday, m.regular = NOW, "2026-11-06", 600, True, True
    m.EXITS, m.LOG, m.HOME = str(tmp_path), str(tmp_path / "w.log"), str(tmp_path)
    m.yq = lambda s: {"last": 100.0, "close": 99.0, "raw": None}
    m.et_quotes = lambda syms: {}
    m.news = lambda s: []
    return m


def put(tmp_path, name, plan):
    (tmp_path / name).write_text(json.dumps(plan))


def cli(tmp_path, *args):
    p = subprocess.run([sys.executable, "-I", str(need("position_watch.py")), "--exits", str(tmp_path),
                        "--posdir", str(tmp_path), "--verdict-log", str(tmp_path / "v.log"),
                        "--portfolio", str(tmp_path / "ps.json"), *args],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


@pytest.mark.parametrize("plan,ok", [
    ({"expiry": "2026-12-18", "thesis": "reports ~3/2027"}, False),                 # GME case: thesis text
    ({"expiry": "2027-06-18", "thesis_horizon": "2027-03-23"}, True),
    ({"expiry": "2026-12-18", "thesis_horizon": {"target_date": "2027-03-23"}}, False),
    ({"expiry": "2026-12-18", "thesis": "no date here"}, None),
    ({"vehicle": "SHARES", "_shares": True}, True),
])
def test_horizon_check(pw, plan, ok):
    assert pw.horizon_check(plan)["ok"] is ok


def test_horizon_from_research_file(pw, tmp_path):
    (tmp_path / "r.md").write_text('x\n"horizon": {"target_date": "2027-02-05"}\n')
    hc = pw.horizon_check({"expiry": "2026-12-18", "research_file": "r.md"})
    assert hc["ok"] is False and hc["horizon"] == "2027-02-05" and "research" in hc["source"]


def test_option_tick_wake_text_shows_flag(pw, tmp_path, capsys):
    put(tmp_path, "GME-25C-1218.json", OPT)
    pw.et_option = lambda p: {"bid": 1.5, "ask": 1.6, "mid": 1.55, "iv": 1}
    pw._watch({})
    out = capsys.readouterr().out
    assert "horizon_vs_vehicle_ok=false" in out and "2027-03-01" in out and "never sells" in out


def test_shares_tick_makes_no_chain_call(pw, tmp_path, capsys):
    put(tmp_path, "MNST-SHARES.json", SHARES)

    def boom(p):
        raise AssertionError("chain read for a shares holding")
    pw.et_option = boom
    pw._watch({})
    out = capsys.readouterr().out
    assert "SHARES x2" in out and "no chain read" in out and "horizon_vs_vehicle_ok" not in out
    assert "failed" not in (tmp_path / "w.log").read_text()


def test_shares_file_needs_no_expiry_and_expired_option_still_errors(pw, tmp_path):
    put(tmp_path, "AAA-SHARES.json", {"symbol": "AAA", "vehicle": "SHARES", "qty": 1, "watch": True})
    put(tmp_path, "BBB-1C-0101.json", {"symbol": "BBB", "right": "Call", "strike": 1, "expiry": "2026-01-01", "watch": True})
    plans = pw.load_plans(str(tmp_path))
    assert any(p.get("symbol") == "AAA" and "_error" not in p for p in plans)
    assert any("expired" in p.get("_error", "") for p in plans)


def test_verdict_on_change_close_and_sell(tmp_path):
    put(tmp_path, "MNST-SHARES.json", SHARES)

    def hist():
        return json.loads((tmp_path / "MNST-SHARES.json").read_text()).get("verdict_history", [])
    assert "written (changed)" in cli(tmp_path, "--verdict", "MNST", "same", "first")[1] and len(hist()) == 1
    out = cli(tmp_path, "--verdict", "MNST", "same", "again", "--decision", "HOLD")[1]
    assert "NOT written" in out and len(hist()) == 1
    assert "same-as-last SAME" in (tmp_path / "v.log").read_text()
    assert "again" not in (tmp_path / "MNST.md").read_text()
    assert "written (close)" in cli(tmp_path, "--verdict", "MNST", "same", "close", "--close")[1] and len(hist()) == 2
    assert "written (changed)" in cli(tmp_path, "--verdict", "MNST", "weaker", "down")[1] and len(hist()) == 3
    cli(tmp_path, "--verdict", "MNST", "weaker", "sell", "--decision", "SELL")
    assert "written (sell/trim)" in cli(tmp_path, "--verdict", "MNST", "weaker", "sell again", "--decision", "SELL")[1]
    assert hist()[-1]["decision"] == "SELL" and len(hist()) == 5


TEXT_HIST = ["2026-11-24 12:05 CT | same | HOLD | DEFEND, IGV LAGGING | with a bar in the reason",
             "2026-11-25 11:47 CT | stronger | HOLD | DEFEND, beats sector"]


def test_hist_entry_parses_text_and_dict(pw):
    e = pw._hist_entry(TEXT_HIST[0])
    assert e == {"at": "2026-11-24 12:05 CT", "verdict": "same", "decision": "HOLD",
                 "reason": "DEFEND, IGV LAGGING | with a bar in the reason"}
    d = {"at": "x", "verdict": "weaker", "decision": "SELL"}
    assert pw._hist_entry(d) is d
    for bad in ("", "no bars here", "a | b | HOLD | r", "a | same |  | r", 5, None, ["x"]):
        assert pw._hist_entry(bad) is None


def test_verdict_after_text_entry_same_is_not_written(tmp_path):
    put(tmp_path, "ANT-SHARES.json", {**SHARES, "symbol": "ANT", "verdict_history": list(TEXT_HIST)})
    rc, out = cli(tmp_path, "--verdict", "ANT", "stronger", "again", "--decision", "HOLD")
    assert rc == 0 and "Traceback" not in out and "NOT written" in out and "last at 2026-11-25 11:47 CT" in out
    assert json.loads((tmp_path / "ANT-SHARES.json").read_text())["verdict_history"] == TEXT_HIST


def test_verdict_after_text_entry_change_appends_dict_and_keeps_text(tmp_path):
    put(tmp_path, "ANT-SHARES.json", {**SHARES, "symbol": "ANT", "verdict_history": list(TEXT_HIST)})
    rc, out = cli(tmp_path, "--verdict", "ANT", "weaker", "down", "--decision", "HOLD")
    hist = json.loads((tmp_path / "ANT-SHARES.json").read_text())["verdict_history"]
    assert rc == 0 and "written (changed)" in out
    assert hist[:2] == TEXT_HIST and len(hist) == 3                 # old text entries are not rewritten
    assert isinstance(hist[2], dict) and hist[2]["verdict"] == "weaker" and hist[2]["changed"] is True


def test_verdict_unparsable_last_entry_warns_and_writes(tmp_path):
    put(tmp_path, "ANT-SHARES.json", {**SHARES, "symbol": "ANT", "verdict_history": [TEXT_HIST[0], "garbage line"]})
    rc, out = cli(tmp_path, "--verdict", "ANT", "same", "fresh")
    hist = json.loads((tmp_path / "ANT-SHARES.json").read_text())["verdict_history"]
    assert rc == 0 and "Traceback" not in out and out.count("warning:") == 1 and "written (changed)" in out
    assert len(hist) == 3 and hist[2]["reason"] == "fresh"


def test_gate_order_ignores_text_history_entries(tmp_path):
    go = importlib.util.spec_from_file_location("gate_order_under_test", need("gate_order.py"))
    g = importlib.util.module_from_spec(go)
    go.loader.exec_module(g)
    now = dt.datetime(2026, 11, 25, 11, 50).timestamp()                 # 3 min after the text entry "11:47 CT"
    plan = tmp_path / "ANT-SHARES.json"
    plan.write_text(json.dumps({"verdict_history": ["2026-11-25 11:47 CT | weaker | SELL | fresh text sell"]}))
    got, why = g.fresh_verdict(str(plan), now)
    assert got is None and "no timestamped entry" in why             # a text entry never counts as a fresh verdict


def test_new_holding_refusals_and_write(tmp_path):
    (tmp_path / "ps.json").write_text(json.dumps(PORT))
    rc, out = cli(tmp_path, "--new-holding", "XYZ", "--vehicle", "SHARES", "--qty", "1", "--cost", "10")
    assert rc != 0 and "not held" in out
    rc, out = cli(tmp_path, "--new-holding", "MNST", "--vehicle", "SHARES", "--qty", "5", "--cost", "10")
    assert rc != 0 and "more than the 2" in out
    rc, out = cli(tmp_path, "--new-holding", "MNST", "--vehicle", "SHARES", "--qty", "1", "--cost", "50")
    assert rc == 0
    h = json.loads((tmp_path / "MNST-SHARES.json").read_text())
    assert h["vehicle"] == "SHARES" and h["qty"] == 1 and h["cost"] == 50 and h["watch"] is True
    rc, out = cli(tmp_path, "--new-holding", "MNST", "--vehicle", "SHARES", "--qty", "1", "--cost", "50")
    assert rc != 0 and "exists" in out
