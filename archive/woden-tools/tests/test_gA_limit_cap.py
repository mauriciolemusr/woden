"""Lane gA, acceptance r2 fix 1: numeric vehicle.limit_cap. gate_pitch refuses a limit above min(live mid, model at the LIVE chain IV).

Offline: option_contract / options_headroom are faked, the clock is frozen. MCHP Dec18 55P: the file said 'limit = min(live mid, model ~1.70)'
in prose only; nothing in code compared a limit to a cap.
"""
import datetime as dt
import math

import pytest

import fxc_helpers as x
import gate_helpers as h

pytestmark = pytest.mark.skipif(not h.available(), reason="Woden gate scripts not on this machine")

SPOT, IV = 64.0, 0.62
PUT = {"kind": "PUT", "qty": 1, "strike": 55.0, "expiry": "2026-12-18"}
NOW = dt.datetime(2026, 11, 9, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))


@pytest.fixture(scope="module")
def gp():
    return h.load("gate_pitch")


def run(gp, tmp_path, monkeypatch, veh, bid=3.5, ask=4.7, iv=IV, spot=SPOT):
    c = dict(x.contract(oi=500, bid=bid, ask=ask, quote_type="REALTIME"), iv=iv)
    root = x.scratch(tmp_path, x.REAL_PITCH)
    monkeypatch.setattr(gp, "option_contract", lambda *a, **k: (c, None))
    monkeypatch.setattr(gp, "options_headroom", lambda p: (578.42, "t", True, None))
    monkeypatch.setattr(gp.g, "now", lambda: NOW)
    facts = {"quote": {"mid": spot}} if spot is not None else {}
    lines, refs = gp.option_bar(x.paths_of(gp, root), "MCHP", {"vehicle": dict(PUT, **veh)}, facts)
    return {b["check"]: b for b in lines}, refs, facts


def model_cap(gp, mid):
    days = (dt.date(2026, 12, 18) - NOW.date()).days + 0.5
    model = gp.bs_price(SPOT, 55.0, days / 365.0, gp.MODEL_RATE, IV, "PUT")
    return min(mid, model), model


def test_limit_above_the_cap_is_refused_and_at_the_cap_passes(gp, tmp_path, monkeypatch):
    cap, model = model_cap(gp, 4.1)          # mid 4.10 is far above the model, so the model sets the cap
    assert cap == model < 4.1
    top = math.floor(cap * 100) / 100.0      # the highest cent that is not above the cap
    lines, refs, facts = run(gp, tmp_path / "a", monkeypatch, {"limit_cap": top + 0.02})
    assert lines["limit_cap"]["result"] == "REFUSE" and any("[limit_cap]" in r for r in refs)
    assert "ABOVE the cap" in lines["limit_cap"]["text"]
    lines, refs, _ = run(gp, tmp_path / "b", monkeypatch, {"limit_cap": top})
    assert lines["limit_cap"]["result"] == "PASS" and not any("[limit_cap]" in r for r in refs)
    lines, _, _ = run(gp, tmp_path / "c", monkeypatch, {"limit_cap": 1.0, "limit": top + 0.05})   # vehicle.limit wins over limit_cap
    assert lines["limit_cap"]["result"] == "REFUSE" and "[vehicle.limit]" in lines["limit_cap"]["text"]


def test_line_prints_mid_model_iv_cap_and_planned_limit_and_the_cap_is_the_smaller_of_mid_and_model(gp, tmp_path, monkeypatch):
    cap, model = model_cap(gp, 4.1)
    lines, _, facts = run(gp, tmp_path / "a", monkeypatch, {"limit_cap": 1.0})
    t = lines["limit_cap"]["text"]
    for want in ("live mid 4.10", "model %.2f" % model, "Black-Scholes", "IV 0.6200 from the chain", "r 4.00%", "cap %.2f" % cap, "planned limit 1.00 [vehicle.limit_cap]"):
        assert want in t, (want, t)
    # a cheap mid under the model: the mid is the cap
    lines, _, _ = run(gp, tmp_path / "b", monkeypatch, {"limit_cap": 1.0}, bid=0.9, ask=1.1)
    assert "live mid 1.00" in lines["limit_cap"]["text"] and "cap 1.00 = min(mid, model)" in lines["limit_cap"]["text"]
    lines, refs, _ = run(gp, tmp_path / "c", monkeypatch, {"limit_cap": 1.01}, bid=0.9, ask=1.1)
    assert lines["limit_cap"]["result"] == "REFUSE"


def test_cap_fails_closed_when_it_cannot_be_priced_and_warns_when_the_file_has_no_limit(gp, tmp_path, monkeypatch):
    lines, refs, _ = run(gp, tmp_path / "a", monkeypatch, {"limit_cap": 1.5}, iv=None)
    assert lines["limit_cap"]["result"] == "REFUSE" and "no IV in the chain row" in lines["limit_cap"]["text"] and any("[limit_cap]" in r for r in refs)
    lines, _, _ = run(gp, tmp_path / "b", monkeypatch, {"limit_cap": 1.5}, spot=None)
    assert lines["limit_cap"]["result"] == "REFUSE" and "no live underlying price" in lines["limit_cap"]["text"]
    lines, refs, _ = run(gp, tmp_path / "c", monkeypatch, {})                       # no limit anywhere: cap printed, nothing to compare
    assert lines["limit_cap"]["result"] == "WARN" and "cap not enforced" in lines["limit_cap"]["text"] and not any("[limit_cap]" in r for r in refs)


def test_black_scholes_helper_matches_a_textbook_value_and_put_call_parity(gp):
    call = gp.bs_price(100, 100, 1.0, 0.05, 0.2, "CALL")
    put = gp.bs_price(100, 100, 1.0, 0.05, 0.2, "PUT")
    assert call == pytest.approx(10.4506, abs=1e-3) and put == pytest.approx(5.5735, abs=1e-3)
    assert call - put == pytest.approx(100 - 100 * math.exp(-0.05), abs=1e-9)
    with pytest.raises(ValueError):
        gp.bs_price(100, 100, 0, 0.05, 0.2, "CALL")
