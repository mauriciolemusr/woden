"""Lane gA, acceptance r2 fix 2: the spread gate also runs at the planned entry, and prints both spreads. Block 30 / flag 20 stay.

MCHP Dec18 55P: 1.20 wide at the 4.10 closing mid = 29.3% (0.7 pt under the block, passed). The plan buys near 1.70: 1.20 / 1.70 = 70.6%.
"""
import json

import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


MCHP = dict(bid=3.5, ask=4.7)   # mid 4.10, width 1.20


def test_spread_at_the_planned_entry_refuses_and_both_spreads_are_printed(gp, tmp_path, monkeypatch):
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(**MCHP), vehicle=dict(x.OPT, limit_cap=1.70))
    t = lines["liquidity"]["text"]
    assert lines["liquidity"]["result"] == "REFUSE" and any("[liquidity]" in r for r in refs)
    assert "close-quote spread 29.3% of mid 4.10" in t and "live spread 70.6% of planned entry 1.70" in t
    assert "live spread 70.6% of the planned entry 1.70 > max_spread_pct_mid 30" in t
    # the same contract with no planned limit: as before (29.3% -> WARN), and both spreads still print (equal, entry = live mid)
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(**MCHP))
    t = lines["liquidity"]["text"]
    assert lines["liquidity"]["result"] == "WARN" and not any("[liquidity]" in r for r in refs)
    assert "close-quote spread 29.3% of mid 4.10" in t and "live spread 29.3% of live mid (no planned limit) 4.10" in t


def test_a_limit_near_the_mid_keeps_the_old_result(gp, tmp_path, monkeypatch):
    lines, _, _ = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(bid=3.9, ask=4.3), vehicle=dict(x.OPT, limit_cap=4.0))  # 10% both ways
    assert lines["liquidity"]["result"] == "PASS" and "live spread 10.0% of planned entry 4.00" in lines["liquidity"]["text"]


def test_spread_levels_are_unchanged_block_30_flag_20(gp, tmp_path, monkeypatch):
    assert gp.PITCH_DEFAULTS["max_spread_pct_mid"] == 30 and gp.PITCH_DEFAULTS["flag_spread_pct_mid"] == 20
    assert x.REAL_PITCH["max_spread_pct_mid"] == 30 and x.REAL_PITCH["flag_spread_pct_mid"] == 20
    cfg = h.SCRIPTS.parent / "workspace" / "state" / "scout_config.json"
    if cfg.exists():   # the live file: main owns it, this lane does not touch it
        pit = json.loads(cfg.read_text(encoding="utf-8")).get("pitch") or {}
        assert (pit.get("max_spread_pct_mid"), pit.get("flag_spread_pct_mid")) == (30, 20)
    lines, _, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(bid=3.4, ask=4.6))      # 30.0% exactly: not over the block
    assert lines["liquidity"]["result"] == "WARN"
    lines, _, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(bid=3.39, ask=4.61))    # 30.5%: over
    assert lines["liquidity"]["result"] == "REFUSE"
