"""Lane hA, acceptance r3 D1 + D5: vehicle_check.py (spread / cost at the planned entry) and the gate_pitch stale-limit_cap rule.

Offline: chain row, stock quote and headroom are faked. MCHP Dec18 55P: spot 58.35, trigger 66.75, chain IV 0.68, bid 3.50 ask 4.70.
At the trigger the put models near 1.0-1.5, so 1.20 of spread is far over 30% of the entry.
"""
import datetime as dt
import importlib.util
import sys

import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not (h.available() and (h.SCRIPTS / "vehicle_check.py").is_file()), reason="Woden scripts not on this machine")

NOW = dt.datetime(2026, 11, 9, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PUT = {"kind": "PUT", "qty": 1, "strike": 55.0, "expiry": "2026-12-18"}


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


@pytest.fixture(scope="module")
def vc():
    sys.path.insert(0, str(h.SCRIPTS))
    spec = importlib.util.spec_from_file_location("vehicle_check_under_test", h.SCRIPTS / "vehicle_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_vc(vc, tmp_path, monkeypatch, spot=58.35, bid=3.5, ask=4.7, oi=344, iv=0.68, headroom=578.42, trigger=66.75,
           strike=55.0, right="PUT", qty=1, allowed=True):
    c = dict(x.contract(oi=oi, bid=bid, ask=ask), iv=iv)
    monkeypatch.setattr(vc.gp, "option_contract", lambda *a, **k: (c, None))
    monkeypatch.setattr(vc.gp, "options_headroom", lambda p: (headroom, "t", allowed, None))
    monkeypatch.setattr(vc.g, "stock_quote", lambda s: ({"All": {"bid": spot - 0.01, "ask": spot + 0.01}}, 1.0, None))
    root = x.scratch(tmp_path, x.REAL_PITCH)
    return vc.check("MCHP", right, strike, "2026-12-18", qty, trigger, vc.g.root_paths(str(root)), NOW)


def test_mchp_case_models_about_one_at_the_trigger_and_the_spread_at_entry_is_data_only(vc, tmp_path, monkeypatch):
    r = run_vc(vc, tmp_path, monkeypatch)
    assert r["spot"] == pytest.approx(58.35) and r["mid"] == pytest.approx(4.1)
    assert 0.8 < r["model_at_trigger"] < 1.6 and r["planned_entry"] == r["model_at_trigger"] and r["planned_entry_src"] == "model_at_trigger"
    assert r["cap_now"] == pytest.approx(min(4.1, r["model_now"])) and r["model_now"] > r["model_at_trigger"]
    assert r["spread_pct_mid"] == pytest.approx(29.27, abs=0.01) and r["spread_pct_entry"] > 30
    assert r["spread_pct_entry"] == pytest.approx(1.2 / r["planned_entry"] * 100, abs=0.05)
    assert r["armed_ok"] is True and r["reasons"] == []   # sA: was armed_ok False on the spread at the planned entry
    assert r["spread_cost_usd"] == pytest.approx(120.0)
    assert r["cost_entry"] == pytest.approx(r["planned_entry"] * 100, abs=0.01)


def test_liquid_case_is_armed_ok_with_and_without_a_trigger_price(vc, tmp_path, monkeypatch):
    kw = dict(spot=100.0, bid=3.9, ask=4.1, strike=95.0, oi=800, iv=0.35, headroom=900.0)
    r = run_vc(vc, tmp_path / "a", monkeypatch, trigger=None, **kw)
    assert r["armed_ok"] is True and r["reasons"] == [] and r["planned_entry_src"] == "cap_now"
    assert r["planned_entry"] == r["cap_now"] and r["model_at_trigger"] is None
    r = run_vc(vc, tmp_path / "b", monkeypatch, trigger=99.0, **kw)
    assert r["armed_ok"] is True and r["spread_pct_entry"] <= 30 and r["planned_entry_src"] == "model_at_trigger"


def test_low_oi_and_cost_over_headroom_each_block_armed(vc, tmp_path, monkeypatch):
    kw = dict(spot=100.0, bid=3.9, ask=4.1, strike=95.0, iv=0.35, trigger=None)
    r = run_vc(vc, tmp_path / "a", monkeypatch, oi=50, headroom=900.0, **kw)
    assert r["armed_ok"] is False and any("OI 50 < min 100" in s for s in r["reasons"])
    r = run_vc(vc, tmp_path / "b", monkeypatch, oi=800, headroom=100.0, **kw)
    assert r["armed_ok"] is False and any("options headroom $100.00" in s for s in r["reasons"])
    r = run_vc(vc, tmp_path / "c", monkeypatch, oi=800, headroom=900.0, iv=None, **{k: v for k, v in kw.items() if k != "iv"})
    assert r["armed_ok"] is False and any("model_now cannot be computed" in s for s in r["reasons"])   # fails closed


def test_cli_exits_2_on_its_own_error_and_0_when_it_ran(vc, monkeypatch, capsys):
    assert vc.main(["--sym", "MCHP", "--right", "PUT", "--strike", "55", "--expiry", "2026-12-18", "--qty", "0"]) == 2
    monkeypatch.setattr(vc, "check", lambda *a, **k: {"sym": "MCHP", "armed_ok": False, "reasons": ["x"]})
    assert vc.main(["--sym", "MCHP", "--right", "PUT", "--strike", "55", "--expiry", "2026-12-18", "--qty", "1", "--json"]) == 0
    assert '"armed_ok": false' in capsys.readouterr().out


# ---------------------------------------------------------------- gate_pitch D1
def run_gate(gp, tmp_path, monkeypatch, veh, trigger, spot=58.35, bid=3.5, ask=4.7, iv=0.68):
    c = dict(x.contract(oi=344, bid=bid, ask=ask, quote_type="REALTIME"), iv=iv)
    root = x.scratch(tmp_path, x.REAL_PITCH)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (c, None))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (578.42, "t", True, None))
    monkeypatch.setattr(gp.g, "now", lambda: NOW)
    facts = {"quote": {"px_used": spot, "mid": spot}}
    vobj = {"vehicle": dict(PUT, **veh)}
    if trigger is not None:
        vobj["trigger"] = trigger
    lines, refs = gp.option_bar(x.paths_of(gp, root), "MCHP", vobj, facts)
    return {b["check"]: b for b in lines}, refs, facts


def test_gate_ignores_a_stale_limit_cap_when_the_trigger_is_over_1_percent_from_spot(gp, tmp_path, monkeypatch):
    lines, refs, facts = run_gate(gp, tmp_path, monkeypatch, {"limit_cap": 3.44}, {"zone": [65.5, 68.0]})
    t = lines["limit_cap"]["text"]
    model = gp.model_price("PUT", 55.0, "2026-12-18", 0.68, 58.35, NOW)[0]
    assert "recomputed now" in t and "stored limit_cap 3.44 ignored" in t and "[vehicle.limit_cap]" not in t
    src = facts["limit_cap_source"]
    assert src["stored"] == 3.44 and src["trigger_px"] == pytest.approx(66.75) and src["drift_pct"] > 14
    assert src["used"] == pytest.approx(min(4.1, model))
    assert "live spread" in lines["liquidity"]["text"]           # the spread-at-planned-entry print stays


def test_gate_keeps_the_stored_limit_cap_when_the_trigger_is_within_1_percent_or_a_limit_is_set(gp, tmp_path, monkeypatch):
    lines, _, facts = run_gate(gp, tmp_path / "a", monkeypatch, {"limit_cap": 3.3}, {"level": 58.6})   # 0.43% from spot
    assert "[vehicle.limit_cap]" in lines["limit_cap"]["text"] and "limit_cap_source" not in facts
    lines, _, facts = run_gate(gp, tmp_path / "b", monkeypatch, {"limit": 3.0, "limit_cap": 3.44}, {"level": 66.75})   # an explicit limit stays
    assert "[vehicle.limit]" in lines["limit_cap"]["text"] and "limit_cap_source" not in facts
    lines, _, facts = run_gate(gp, tmp_path / "c", monkeypatch, {"limit_cap": 3.44}, None)   # no trigger in the file: unchanged
    assert "[vehicle.limit_cap]" in lines["limit_cap"]["text"] and "limit_cap_source" not in facts


def test_gate_fails_closed_when_a_stale_cap_is_dropped_and_the_model_cannot_run(gp, tmp_path, monkeypatch):
    lines, refs, _ = run_gate(gp, tmp_path, monkeypatch, {"limit_cap": 3.44}, {"level": 66.75}, iv=None)
    assert lines["limit_cap"]["result"] == "REFUSE" and any("[limit_cap]" in r for r in refs)
    assert "stored limit_cap 3.44 ignored" in lines["limit_cap"]["text"] or "cannot compute the cap" in lines["limit_cap"]["text"]
