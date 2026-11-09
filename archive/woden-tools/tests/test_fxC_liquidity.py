"""Lane fxC: liquidity line of the scouting pitch bar in gate_pitch (strike OI, spread % of mid). R18 no thin plays.

Evidence: IRTC Dec18 95P had OI 6, volume 0, spread 39% of mid. Thresholds come from scout_config.json `pitch`.
"""
import json

import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def test_strike_oi_below_the_minimum_refuses(gp, tmp_path, monkeypatch):
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(oi=99))
    assert lines["liquidity"]["result"] == "REFUSE" and "strike OI 99 < min_strike_oi 100" in lines["liquidity"]["text"]
    assert any("[liquidity]" in r for r in refs)
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(oi=100))  # at the minimum: passes
    assert lines["liquidity"]["result"] == "PASS" and not any("[liquidity]" in r for r in refs)


def test_oi_floor_comes_from_the_config(gp, tmp_path, monkeypatch):
    pitch = dict(x.REAL_PITCH, min_strike_oi=1000)
    lines, _, _ = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(oi=500), pitch=pitch)
    assert lines["liquidity"]["result"] == "REFUSE" and "min_strike_oi 1000" in lines["liquidity"]["text"]


def test_spread_over_the_flag_warns_and_does_not_refuse(gp, tmp_path, monkeypatch):
    # bid 3.5 ask 4.5 -> mid 4.0, spread 25% of mid
    lines, refs, _ = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(bid=3.5, ask=4.5))
    assert lines["liquidity"]["result"] == "WARN" and "spread 25.0% of mid is over the flag 20%" in lines["liquidity"]["text"]
    assert not any("[liquidity]" in r for r in refs)


def test_spread_over_the_max_refuses_and_exactly_the_max_does_not(gp, tmp_path, monkeypatch):
    # bid 3.4 ask 4.6 -> mid 4.0, spread 30.0%: not over the max -> WARN
    lines, _, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(bid=3.4, ask=4.6))
    assert lines["liquidity"]["result"] == "WARN"
    # bid 7.1 ask 10.5 (the IRTC 95P at the 11/06 close) -> 38.6%
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(bid=7.1, ask=10.5))
    assert lines["liquidity"]["result"] == "REFUSE" and "spread 38.6% of mid > max_spread_pct_mid 30" in lines["liquidity"]["text"]
    assert any("[liquidity]" in r for r in refs)


def test_unreadable_chain_and_bad_quotes_fail_closed(gp, tmp_path, monkeypatch):
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, None)
    assert lines["liquidity"]["result"] == "REFUSE" and lines["premium"]["result"] == "REFUSE" and "fail closed" in lines["liquidity"]["text"]
    lines, _, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(bid=0.0, ask=0.0))  # zero mid: no valid spread
    assert lines["liquidity"]["result"] == "REFUSE" and "no valid bid/ask" in lines["liquidity"]["text"]


def test_missing_config_uses_the_defaults_and_says_so(gp, tmp_path, monkeypatch):
    facts = {}
    root = x.scratch(tmp_path, pitch=None)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (x.contract(oi=50), None))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (500.0, "t", True, None))
    lines, _ = gp.option_bar(x.paths_of(gp, root), x.SYM, {"vehicle": dict(x.OPT)}, facts)
    assert lines[0]["result"] == "REFUSE" and "min_strike_oi 100" in lines[0]["text"]
    assert any("scout_config.json missing" in w for w in facts["warnings"])


def test_shares_vehicle_skips_liquidity_and_premium(gp, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: called.append(a) or (None, "must not be called"))
    root = x.scratch(tmp_path, x.REAL_PITCH)
    lines, refs = gp.option_bar(x.paths_of(gp, root), x.SYM, {"vehicle": {"kind": "SHARES", "qty": 3}}, {})
    assert lines == [] and refs == [] and called == []


def test_option_contract_reads_oi_volume_bid_ask_from_a_real_irtc_chain(gp, monkeypatch):
    chain = json.loads((h.Path(__file__).parent / "fixtures" / "fxC_irtc_chain.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(gp.g, "etrade", lambda args, timeout=90: chain)
    c, prob = gp.option_contract("IRTC", "2026-12-18", 95.0, "PUT")
    assert prob is None
    assert (c["oi"], c["volume"], c["bid"], c["ask"]) == (6.0, 0.0, 7.1, 10.5) and abs(c["mid"] - 8.8) < 1e-9
    assert c["quote_type"] == "CLOSING"
    c, prob = gp.option_contract("IRTC", "2026-12-18", 96.0, "PUT")
    assert c is None and "not in the chain" in prob
    monkeypatch.setattr(gp.g, "etrade", lambda args, timeout=90: {"ok": False, "error": "login needed"})
    assert gp.option_contract("IRTC", "2026-12-18", 95.0, "PUT")[1].startswith("chain pull failed")
