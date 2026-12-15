"""Offline tests for the live bid/ask spread gate in the Woden profile's gate_order.py.

gate_order.py lives outside this repo (hermes profile). Tests skip if it is missing.
No E*TRADE calls: g.stock_quote is replaced by a fake quote.
"""
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path("C:/Users/you/AppData/Local/hermes/profiles/woden/scripts")
pytestmark = pytest.mark.skipif(not (SCRIPTS / "gate_order.py").is_file(), reason="gate_order.py not on this machine")


@pytest.fixture(scope="module")
def go():
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("gate_order_under_test", SCRIPTS / "gate_order.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("bid,ask,lim,ok", [
    (10.00, 10.10, 10.05, True),   # mid
    (10.00, 10.10, 10.03, True),   # inside
    (10.00, 10.10, 10.10, False),  # at ask
    (10.00, 10.10, 10.00, False),  # at bid
    (10.00, 10.10, 10.20, False),  # above ask
    (10.00, 10.10, 9.90, False),   # below bid
    (10.00, 10.00, 10.00, True),   # locked market, limit == mid
])
def test_check_spread(go, bid, ask, lim, ok):
    r, prob = go.check_spread(bid, ask, lim)
    assert prob is None
    assert r["ok"] is ok
    assert r["facts"]["mid"] == pytest.approx((bid + ask) / 2)


@pytest.mark.parametrize("bid,ask", [(None, 1.0), (1.0, None), ("x", 1.0), (2.0, 1.0), (0, 0), (-1, 1.0)])
def test_check_spread_fails_closed(go, bid, ask):
    r, prob = go.check_spread(bid, ask, 1.0)
    assert r is None and prob


def _setup(tmp_path, go):
    root = tmp_path / "woden"
    (root / "workspace" / "governance").mkdir(parents=True)
    (root / "fleet").mkdir()
    now = time.time()
    day = go.g.now().date().isoformat()
    (root / "workspace" / "governance" / "gate-log.jsonl").write_text(
        json.dumps({"gate": "pitch", "sym": "TEST", "result": "PASS", "epoch": now, "token": "t",
                    "vehicle": {"type": "EQ", "qty": 1, "limit": 10.05}}) + "\n")  # a PASS carries its vehicle (2026-11-06)
    (root / "fleet" / "decisions.md").write_text(
        '- %s 09:00 | TEST | Owner: "yes buy it" | Meaning: approved\n' % day)
    return root


def _run(go, root, monkeypatch, capsys, quote, limit, age=1.0, reason="test run reason ask"):
    monkeypatch.setattr(go.g, "stock_quote", lambda s: quote)
    argv = ["--account", "1744", "--symbol", "TEST", "--type", "EQ", "--action", "BUY", "--qty", "1",
            "--limit", str(limit), "--term", "DAY", "--reason", reason, "--dry-run", "--no-preview", "--root", str(root)]
    rc = go.main(argv)
    return rc, capsys.readouterr().out, [json.loads(l) for l in (root / "workspace/governance/gate-log.jsonl").read_text().splitlines()]


def q(bid, ask, age=1.0):
    return ({"All": {"bid": bid, "ask": ask}}, age, None)


def _no_quote(sym):
    raise AssertionError("gate_order must not read a quote for a real order")


def test_gate_passes_without_a_quote_read(go, tmp_path, monkeypatch, capsys):
    # 2026-11-25 (owner 11/24 23:47): gate_order checks the approval once. work-order does the price check.
    root = _setup(tmp_path, go)
    rc, out, log = _run(go, root, monkeypatch, capsys, q(10.0, 10.1), 10.05)
    assert rc == 0 and "SPREAD:" not in out
    assert log[-1]["result"] == "DRY_RUN_OK" and "bid" not in log[-1]["facts"]
    monkeypatch.setattr(go.g, "stock_quote", _no_quote)
    monkeypatch.setattr(go.g, "option_quote", _no_quote)
    assert go.main(["--account", "1744", "--symbol", "TEST", "--type", "EQ", "--action", "BUY", "--qty", "1", "--max-price",
                    "10.10", "--term", "DAY", "--reason", "test run reason", "--dry-run", "--no-preview", "--root", str(root)]) == 0


def test_a_price_at_the_ask_is_only_a_cap_and_is_not_refused(go, tmp_path, monkeypatch, capsys):
    # 2026-11-25 (owner 11/24 23:47): gate_order checks the approval once. work-order does the price check.
    root = _setup(tmp_path, go)
    rc, out, log = _run(go, root, monkeypatch, capsys, q(10.0, 10.1), 10.10)
    assert rc == 0 and log[-1]["result"] == "DRY_RUN_OK"


def test_gate_order_does_not_refuse_on_a_quote(go, tmp_path, monkeypatch, capsys):
    # 2026-11-25 (owner 11/24 23:47): gate_order checks the approval once. work-order does the price check.
    root = _setup(tmp_path, go)
    rc, out, _ = _run(go, root, monkeypatch, capsys, (None, None, "quote pull failed: boom"), 10.05)
    assert rc == 0 and "fail closed" not in out


# ---- p0x 2026-11-06: one-cent spread (live MNST 46.51 / 46.52) ----
@pytest.mark.parametrize("bid,ask,lim,side,ok", [
    (46.51, 46.52, 46.51, "BUY", True),    # resting at the bid is allowed on a one-cent spread
    (46.51, 46.52, 46.52, "BUY", False),   # never buy at the ask
    (46.52, 46.53, 46.53, "BUY", False),   # was a float accident that passed
    (46.52, 46.53, 46.53, None, False),    # same, with no side given
    (46.51, 46.52, 46.52, "SELL", True),   # a sale rests at the ask
    (46.51, 46.52, 46.51, "SELL", False),  # a sale at the bid gives the spread away
    (46.51, 46.52, 46.515, "BUY", True),   # the mid still passes
    (10.00, 10.05, 10.00, "BUY", False),   # a five-cent spread has room inside: the bid alone is not enough
])
def test_check_spread_one_cent(go, bid, ask, lim, side, ok):
    r, prob = go.check_spread(bid, ask, lim, side)
    assert prob is None and r["ok"] is ok
