"""Lane fxC: gate_pitch main() wiring of the new bar lines (scratch root, fake chain) + the R2 prompt text."""
import re
from pathlib import Path

import pytest

import fxc_helpers as x
import gate_helpers as h
import test_scE_pitch_bar as e  # scE scratch builder: v1 MSFT ticker + review, merge file, fake stock quote

SCRIPTS = h.SCRIPTS
pytestmark = pytest.mark.skipif(
    not (h.available() and (SCRIPTS / "validate_report.py").is_file()), reason="Woden gate scripts not on this machine")


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def as_option(t):
    return e.scout(t).replace('"vehicle":{"kind":"SHARES","qty":1,"strike":null,"expiry":null,',
                              '"vehicle":{"kind":"CALL","qty":1,"strike":520.0,"expiry":"2027-03-19",')


def test_option_pitch_prints_liquidity_premium_and_refuses_a_thin_contract(gp, tmp_path, monkeypatch, capsys):
    root = e.build(tmp_path, gp, monkeypatch, ticker=as_option)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (x.contract(oi=6, volume=0, bid=7.1, ask=10.5, quote_type="CLOSING"), None))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (578.42, "2026-11-09T01:43:15-05:00", True, None))
    rc, out, rec = e.run(gp, root, capsys)
    bars = {b["check"]: b for b in rec["facts"]["bar"]}
    assert rc == 2 and rec["result"] == "FAIL"
    assert bars["liquidity"]["result"] == "REFUSE" and bars["premium"]["result"] == "REFUSE"
    assert "BAR liquidity REFUSE | strike OI 6 < min_strike_oi 100" in out and "BAR premium  REFUSE | 1 contract(s) x mid 8.80 x 100 = $880.00" in out
    assert any("[liquidity]" in m for m in rec["missing"]) and any("[premium]" in m for m in rec["missing"])


def test_option_pitch_with_a_liquid_cheap_contract_passes_with_the_new_lines(gp, tmp_path, monkeypatch, capsys):
    root = e.build(tmp_path, gp, monkeypatch, ticker=as_option)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (x.contract(oi=900, bid=3.0, ask=3.2), None))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (578.42, "t", True, None))
    rc, out, rec = e.run(gp, root, capsys)
    bars = {b["check"]: b["result"] for b in rec["facts"]["bar"]}
    assert bars["liquidity"] == "PASS" and bars["premium"] == "PASS"
    assert [b["check"] for b in rec["facts"]["bar"]][-3:] == ["liquidity", "limit_cap", "premium"]  # after the scE lines; conviction 58 prints no thin_edge line


def test_shares_pitch_gets_no_liquidity_or_premium_line(gp, tmp_path, monkeypatch, capsys):
    root = e.build(tmp_path, gp, monkeypatch)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (_ for _ in ()).throw(AssertionError("chain read for a shares pitch")))
    rc, out, rec = e.run(gp, root, capsys)
    assert rc == 0, out
    assert [b["check"] for b in rec["facts"]["bar"]] == ["angles", "levels", "critic", "trend", "chase", "expiry", "earnings"]


def test_thin_conviction_with_one_independent_source_is_refused_by_the_gate(gp, tmp_path, monkeypatch, capsys):
    thin = lambda t: e.scout(t).replace('"conviction_pct":58', '"conviction_pct":35')  # noqa: E731
    one = [e.pick(n_independent=1)]
    root = e.build(tmp_path / "a", gp, monkeypatch, ticker=thin, picked=one)
    rc, out, rec = e.run(gp, root, capsys)
    bars = {b["check"]: b for b in rec["facts"]["bar"]}
    assert rc == 2 and bars["thin_edge"]["result"] == "REFUSE" and any("[thin_edge]" in m for m in rec["missing"])
    two = [e.pick(n_independent=2)]
    root = e.build(tmp_path / "b", gp, monkeypatch, ticker=thin, picked=two)
    rc, out, rec = e.run(gp, root, capsys)
    assert {b["check"]: b["result"] for b in rec["facts"]["bar"]}["thin_edge"] == "PASS"
    assert not any("[thin_edge]" in m for m in rec["missing"])


# ---- R2 prompt -------------------------------------------------------------------------------------------------------
def prompt():
    return (SCRIPTS / "research_prompt.md").read_text(encoding="utf-8")


def test_prompt_names_the_three_option_vehicle_checks_and_the_fallback():
    t = prompt()
    for s in ("OPTION VEHICLE CHECKS", "strike OI", "pitch.min_strike_oi (100)", "spread % of mid", "spread is DATA, not a test",
              "1-contract cost", "mid x 100 x qty", "options headroom", "portfolio_state.json",
              "fall back to SHARES", "else the verdict is NO"):
        assert s in t, s
    assert "no spread/OI rejects" not in t  # the old rule contradicted the checks
    assert "pitch.max_spread_pct_mid" not in t and "pitch.flag_spread_pct_mid" not in t  # sB: spread is data, no limit


def test_prompt_has_the_thin_edge_rule():
    t = prompt()
    for s in ("THIN EDGE", "conviction_pct of 40 or less", "2 or more INDEPENDENT sources", "base rate", "33%", "no_reason 'thin edge'"):
        assert s in t, s
    assert len(t.splitlines()) <= 200
    assert re.search(r"OPTION VEHICLE CHECKS and the THIN EDGE rule above", t)  # the analyst goal carries both
