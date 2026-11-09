"""Lane bw: bottom_state.py evaluates the state fresh each run (no carry of BREAK-CONFIRMED). Offline fixtures."""
import datetime as dt
import importlib.util
import json
import subprocess
import sys

import pytest

from _woden_scripts import SCRIPTS, need

NOW = dt.datetime(2026, 11, 9, 11, 56, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PROMPT = SCRIPTS / "prompts" / "bottom-watch.md"


@pytest.fixture(scope="module")
def bs():
    spec = importlib.util.spec_from_file_location("bottom_state_bw", need("bottom_state.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def quote(sym, px, pct=1.0):
    return {"symbol": sym, "price": px, "pctToday": pct, "stale": False, "asOf": "2026-11-09T11:56:00-06:00"}


def pack(spy=752.5, qqq=677.4, pc_spy=0.83, pc_qqq=0.9, pace=0.85, spy_pct=2.3):
    drivers = [{"symbol": s, "price": 1.0, "stale": False, "support": {"belowLow20Close": s == "NVDA"}}
               for s in ("NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO")]
    pcs = [{"symbol": s, "status": "ok", "stale": False,
            "expiries": [{"dte": 0, "putCallVolume": v}]} for s, v in (("SPY", pc_spy), ("QQQ", pc_qqq))]
    return {"asOf": "2026-11-09T11:56:49-06:00",
            "indexes": [quote("SPY", spy, spy_pct), quote("QQQ", qqq, 3.0)], "drivers": drivers,
            "putCall": pcs, "volumePace": [{"symbol": "SPY", "pace": pace, "stale": False}],
            "crossAsset": [quote("HYG", 77, 0.2), quote("LQD", 104, 0.1), quote("^TNX", 4.8, 0.4)],
            "breadth": {"market": {"advancingPct": 76.0}},
            "missing_signals": ["B1/B3 no free source", "B5 needs 10 daily rows"], "partial_signal_set": True}


def macro(vix=20.6, vix3m=21.5, vix_prev=25.6, vix3m_prev=24.6):
    def q(c, p):
        return {"close": c, "previousClose": p, "asOf": "2026-11-09T11:41:00-06:00"}
    return {"vix": q(vix, vix_prev), "vix3m": q(vix3m, vix3m_prev), "vix9d": q(20.2, 27.0)}


PREV_BREAK = {"bottom_state": "BREAK-CONFIRMED", "changed_from": None, "changed_at": None}


def test_up_at_highs_leaves_break_confirmed(bs):
    r = bs.evaluate(pack(), macro(), PREV_BREAK, NOW)
    # lane bb: the old "B7 reclaim + contango -> BOTTOM-FORMING" path is gone (blueprint 4.2 needs 2 of B3/B6/B9).
    assert r["state"] != "BREAK-CONFIRMED"
    assert r["state"] == "NO-SIGNAL"
    assert r["changed"] and r["changed_from"] == "BREAK-CONFIRMED"
    assert r["state_basis"] == "intraday"
    rows = {x["row"]: x for x in r["rows"]}
    assert rows["B7"]["met"] is True and rows["B6"]["met"] is False  # day 1 of 2
    assert r["partial_signal_set"] is True


def test_real_break_is_break_confirmed(bs):
    r = bs.evaluate(pack(spy=725.0, qqq=640.0, spy_pct=-2.0), macro(vix=29.0, vix3m=25.0, vix_prev=26.0, vix3m_prev=24.0),
                    {"bottom_state": "SELLING"}, NOW)
    assert r["state"] == "BREAK-CONFIRMED"
    assert r["numbers"]["ratio_vix_vix3m"] > 1.10 and r["numbers"]["vix_rising"] is True
    assert r["changed_from"] == "SELLING"


def test_break_level_without_rising_vix_is_not_break_confirmed(bs):
    r = bs.evaluate(pack(spy=725.0, qqq=640.0, spy_pct=-0.5), macro(vix=21.0, vix3m=22.0, vix_prev=22.0), PREV_BREAK, NOW)
    assert r["state"] == "SELLING"


def test_missing_data_is_partial_never_unchanged(bs):
    p = pack()
    p["indexes"] = [quote("QQQ", 677.4)]  # SPY missing
    r = bs.evaluate(p, macro(), PREV_BREAK, NOW)
    assert r["state"] is None and r["partial_signal_set"] is True
    assert r["changed"] is False and any("SPY/QQQ" in m for m in r["missing_signals"])
    r2 = bs.evaluate(None, None, PREV_BREAK, NOW)
    assert r2["state"] is None and r2["partial_signal_set"] is True


def test_capitulation_then_forming_path_uses_previous_state(bs):
    # SPY below the reclaim level (no B7 reclaim), contango back and low put/call: only the CAPITULATION path can reach BOTTOM-FORMING
    # lane bb: B6 met needs 2 days (prior close ratio < 1.0 and VIX < 22), so the fixture gives a calm prior close.
    args = dict(spy=735.0, qqq=655.0, pc_qqq=0.9)
    calm = macro(vix_prev=20.0, vix3m_prev=21.0)
    r = bs.evaluate(pack(**args), calm, {"bottom_state": "CAPITULATION"}, NOW)
    assert r["state"] == "BOTTOM-FORMING"
    r = bs.evaluate(pack(**args), calm, {"bottom_state": "SELLING"}, NOW)
    assert r["state"] == "NO-SIGNAL"


def test_prompt_runs_helper_and_forbids_carry():
    if not PROMPT.exists():
        pytest.skip("prompt not found")
    t = PROMPT.read_text(encoding="utf-8")
    assert "scripts/bottom_state.py" in t and "Never carry the old state" in t
    assert "written reason" in t
