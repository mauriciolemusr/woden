"""scG: the server answers a quote on the FIRST tools/call, sent right after initialize with no wait.

The Hermes `NoneType.call_tool` failure is a client race (see docs/woden-mcp.md, "First-call failure").
These tests prove the server side is not the cause. Offline: the quote data command is stubbed in the child process.
"""

import json
import os
import pathlib
import subprocess
import sys
import time

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"

# The child runs the real server loop. Only the data command is replaced, so no network is used.
STUB_SERVER = (
    "import sys; from woden_mcp import server, tools; "
    "tools._woden_data = lambda *a, **k: '{\"ok\":true,\"command\":\"quote\",\"args\":' + __import__('json').dumps(a) + '}'; "
    "sys.exit(server.main())"
)

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
QUOTE = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "quote", "arguments": {"symbols": ["SPY"]}}}


def _start():
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    env.pop("PYTHONHOME", None)
    return subprocess.Popen([sys.executable, "-I", "-c", STUB_SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env)


def _read_until(proc, wanted_ids, limit=30.0):
    got, end = {}, time.monotonic() + limit
    while wanted_ids - got.keys() and time.monotonic() < end:
        line = proc.stdout.readline()
        if not line:
            break
        reply = json.loads(line)
        got[reply["id"]] = reply
    return got


def test_first_call_quote_right_after_initialize_gets_a_result():
    """initialize, the initialized notification and the quote call go out in ONE write. No tools/list first."""
    proc = _start()
    try:
        proc.stdin.write("".join(json.dumps(m) + "\n" for m in (INIT, INITIALIZED, QUOTE)))
        proc.stdin.flush()
        got = _read_until(proc, {1, 2})
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
    assert got[1]["result"]["serverInfo"]["name"] == "woden"
    assert got[1]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    result = got[2]["result"]
    assert result["isError"] is False
    body = json.loads(result["content"][0]["text"])
    assert body["ok"] is True and body["args"] == ["quote", "SPY"]


def test_initialize_answers_fast_and_loads_no_trade_code():
    """The initialize reply must not wait on a slow import. It also must not pull in the trade or data code."""
    proc = _start()
    try:
        started = time.monotonic()
        proc.stdin.write(json.dumps(INIT) + "\n")
        proc.stdin.flush()
        got = _read_until(proc, {1})
        elapsed = time.monotonic() - started
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
    assert 1 in got
    assert elapsed < 10  # measured near 0.1 s; the margin keeps a loaded CI box green
    probe = subprocess.run(
        [sys.executable, "-I", "-c",
         "import sys; import woden_mcp.server; bad = [m for m in sys.modules if m.startswith(('woden_etrade', 'woden_data'))]; print(bad)"],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(SRC)}, timeout=60)
    assert probe.stdout.strip() == "[]", probe.stdout + probe.stderr
