"""px lane: gate_pitch checks the entry zone and the break level against the bid/ask mid only. No bid/ask = fail closed (no last-trade fallback)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tests/ (gate_helpers)
import gate_helpers as h  # noqa: E402
import test_trade_gate_v1 as v1  # noqa: E402

pytestmark = v1.pytestmark


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def with_quote(monkeypatch, gp, bid, ask, last):
    def q(sym):
        r = h.fake_quote(max(bid, 0.01), max(ask, 0.01))
        r[0]["All"].update(bid=bid, ask=ask, lastTrade=last)
        return r
    monkeypatch.setattr(gp.g, "stock_quote", q)


def test_pitch_uses_the_mid_and_records_basis(gp, tmp_path, monkeypatch, capsys):
    root = v1.build(tmp_path, gp, monkeypatch)
    with_quote(monkeypatch, gp, 516.9, 517.1, 999.0)               # a stale last far above the entry zone is ignored
    rc, out, rec = v1.run(gp, root, capsys)
    q = rec["facts"]["quote"]
    assert rc == 0, out
    assert q["px_used"] == pytest.approx(517.0) and q["basis"] == "mid" and q["mid"] == pytest.approx(517.0)
    assert "mid 517.0" in out


def test_pitch_fails_closed_when_the_quote_has_no_bid_ask_even_with_a_good_last(gp, tmp_path, monkeypatch, capsys):
    root = v1.build(tmp_path, gp, monkeypatch)
    with_quote(monkeypatch, gp, 0.0, 0.0, 517.0)
    rc, out, rec = v1.run(gp, root, capsys)
    assert rc == 2 and rec["result"] == "FAIL"
    assert "px_used" not in rec["facts"]["quote"]
    assert "no live price to check the entry zone against (fail closed)" in out and "no two-sided market" in out
