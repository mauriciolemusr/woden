"""Lane fxC: premium line of the scouting pitch bar in gate_pitch. 1 contract (mid x 100 x qty) vs the options headroom (R8)."""
import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def test_one_contract_over_the_headroom_refuses(gp, tmp_path, monkeypatch):
    # IRTC Dec18 95P: mid 8.80 -> $880 vs headroom $578.42
    lines, refs, facts = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(oi=500, bid=8.6, ask=9.0))
    p = lines["premium"]
    assert p["result"] == "REFUSE" and "1 contract(s) x mid 8.80 x 100 = $880.00 vs options headroom $578.42" in p["text"]
    assert any("[premium]" in r for r in refs) and facts["premium"]["cost_usd"] == 880.0


def test_cost_at_or_under_the_headroom_passes(gp, tmp_path, monkeypatch):
    lines, refs, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(bid=4.0, ask=4.4))  # $420
    assert lines["premium"]["result"] == "PASS" and not any("[premium]" in r for r in refs)
    lines, _, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(bid=4.0, ask=4.4), headroom=420.0)  # exactly equal
    assert lines["premium"]["result"] == "PASS"


def test_qty_multiplies_the_cost(gp, tmp_path, monkeypatch):
    veh = dict(x.OPT, qty=2)  # $420 x 2 = $840 > $578.42
    lines, _, _ = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(bid=4.0, ask=4.4), vehicle=veh)
    assert lines["premium"]["result"] == "REFUSE" and "2 contract(s)" in lines["premium"]["text"] and "$840.00" in lines["premium"]["text"]


def test_numeric_max_premium_in_the_config_can_only_tighten(gp, tmp_path, monkeypatch):
    pitch = dict(x.REAL_PITCH, max_premium_usd=300)
    lines, _, _ = x.run_option_bar(gp, tmp_path, monkeypatch, x.contract(bid=4.0, ask=4.4), pitch=pitch)  # $420 > $300 though < headroom
    assert lines["premium"]["result"] == "REFUSE" and "max_premium_usd $300" in lines["premium"]["text"]


def test_missing_headroom_or_a_full_options_sleeve_refuses(gp, tmp_path, monkeypatch):
    lines, _, _ = x.run_option_bar(gp, tmp_path / "a", monkeypatch, x.contract(), headroom=None)
    assert lines["premium"]["result"] == "REFUSE" and "fail closed" in lines["premium"]["text"]
    lines, _, _ = x.run_option_bar(gp, tmp_path / "b", monkeypatch, x.contract(), headroom=900.0, allowed=False)
    assert lines["premium"]["result"] == "REFUSE" and "newOptionsAllowed false" in lines["premium"]["text"]


def test_options_headroom_reads_portfolio_state_json(gp, tmp_path):
    root = x.scratch(tmp_path)
    d = root / "workspace" / "state"
    d.mkdir(parents=True, exist_ok=True)
    paths = x.paths_of(gp, root)
    assert gp.options_headroom(paths)[3] == "portfolio_state.json missing or unreadable"
    (d / "portfolio_state.json").write_text('{"asOf":"T","options":{"headroomUsd":578.42,"newOptionsAllowed":true}}', encoding="utf-8")
    assert gp.options_headroom(paths) == (578.42, "T", True, None)
    (d / "portfolio_state.json").write_text('{"asOf":"T","options":{}}', encoding="utf-8")
    assert gp.options_headroom(paths)[0] is None and gp.options_headroom(paths)[3]
