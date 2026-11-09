"""Lane bb: bottom_state.py matches blueprint 4.2 (BOTTOM-FORMING = after CAPITULATION + 2 of B3/B6/B9;
CONFIRMED-UPTREND = B4 or B5 with B7 reclaimed). Offline fixtures."""
import datetime as dt
import importlib.util

import pytest

from _woden_scripts import SCRIPTS, need

NOW = dt.datetime(2026, 11, 9, 11, 56, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
PROMPT = SCRIPTS / "prompts" / "bottom-watch.md"


@pytest.fixture(scope="module")
def bs():
    spec = importlib.util.spec_from_file_location("bottom_state_bb", need("bottom_state.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def quote(sym, px, pct=1.0):
    return {"symbol": sym, "price": px, "pctToday": pct, "stale": False, "asOf": "2026-11-09T11:56:00-06:00"}


def pack(spy=752.5, qqq=677.4, pc_spy=0.83, pc_qqq=0.9):
    drivers = [{"symbol": s, "price": 1.0, "stale": False, "support": {"belowLow20Close": False}}
               for s in ("NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "AVGO")]
    pcs = [{"symbol": s, "status": "ok", "stale": False,
            "expiries": [{"dte": 0, "putCallVolume": v}]} for s, v in (("SPY", pc_spy), ("QQQ", pc_qqq))]
    return {"asOf": "2026-11-09T11:56:49-06:00",
            "indexes": [quote("SPY", spy, 0.5), quote("QQQ", qqq, 0.5)], "drivers": drivers, "putCall": pcs,
            "volumePace": [{"symbol": "SPY", "pace": 0.85, "stale": False}],
            "crossAsset": [quote("HYG", 77, 0.2), quote("LQD", 104, 0.1), quote("^TNX", 4.8, 0.4)],
            "breadth": {"market": {"advancingPct": 60.0}}, "missing_signals": [], "partial_signal_set": True}


def macro(vix=20.0, vix3m=21.0, vix_prev=20.5, vix3m_prev=21.5):
    def q(c, p):
        return {"close": c, "previousClose": p, "asOf": "2026-11-09T11:41:00-06:00"}
    return {"vix": q(vix, vix_prev), "vix3m": q(vix3m, vix3m_prev), "vix9d": q(19.0, 20.0)}


def bars(closes, vols, partial_last=False):
    out = [{"date": f"2026-10-{i + 1:02d}", "close": c, "volume": v} for i, (c, v) in enumerate(zip(closes, vols))]
    if partial_last:
        out[-1]["partial"] = True
    return out


# SPY: low close 700 on index 5, then 703, 705, 707, 716 (day 4, +1.27%, volume up), 717.
FTD_CLOSES = [720, 715, 710, 706, 702, 700, 703, 705, 707, 716, 717]
FTD_VOLS = [100, 100, 100, 100, 100, 100, 90, 90, 90, 120, 100]
FLAT_VOLS = [100] * 11
PREV_CAP = {"bottom_state": "CAPITULATION"}


def test_two_of_b3_b6_b9_after_capitulation_is_forming(bs):
    # B6 met (2 days: today and prior close ratio < 1.0 and VIX < 22) + B9 met (both put/call < 1.0) = 2 of B3/B6/B9
    r = bs.evaluate(pack(pc_qqq=0.9), macro(), PREV_CAP, NOW)
    rows = {x["row"]: x for x in r["rows"]}
    assert rows["B6"]["met"] is True and rows["B9"]["met"] is True
    assert r["state"] == "BOTTOM-FORMING"
    assert "2 of B3/B6/B9" in " ".join(r["reasons"])


def test_one_row_after_capitulation_is_not_forming(bs):
    # B6 met, B9 not met (QQQ put/call 1.15) -> only 1 of 3 -> falls to NO-SIGNAL and the reason names the gap
    r = bs.evaluate(pack(pc_qqq=1.15), macro(), PREV_CAP, NOW)
    assert r["state"] == "NO-SIGNAL"
    assert any("only 1 of B3/B6/B9" in x for x in r["reasons"])


def test_contango_plus_reclaim_alone_is_not_forming(bs):
    # The old loose rule: B7 reclaimed + contango back (B6 day 1, B9 not met), from any previous state.
    p, m = pack(pc_qqq=1.15), macro(vix_prev=25.6, vix3m_prev=24.6)
    for prev in ("SELLING", "BREAK-CONFIRMED", "BOTTOM-FORMING", "CAPITULATION"):
        r = bs.evaluate(p, m, {"bottom_state": prev}, NOW)
        assert r["state"] == "NO-SIGNAL", prev
    rows = {x["row"]: x for x in bs.evaluate(p, m, PREV_CAP, NOW)["rows"]}
    assert rows["B7"]["met"] is True and rows["B6"]["met"] is False


def test_forming_needs_a_prior_capitulation(bs):
    # 2 of B3/B6/B9 met, but the previous state is SELLING: not after a CAPITULATION.
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW)
    assert r["state"] == "NO-SIGNAL"
    assert any("prior CAPITULATION" in x for x in r["reasons"])


def test_b4_met_with_b7_reclaimed_is_confirmed_uptrend(bs):
    b = {"SPY": bars(FTD_CLOSES, FTD_VOLS), "QQQ": bars(FTD_CLOSES, FLAT_VOLS)}
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW, b)
    rows = {x["row"]: x for x in r["rows"]}
    assert rows["B4"]["met"] is True and rows["B7"]["met"] is True
    assert r["state"] == "CONFIRMED-UPTREND"
    assert "B4" not in r["not_computed"]


def test_b4_met_without_b7_reclaim_is_not_confirmed(bs):
    b = {"SPY": bars(FTD_CLOSES, FTD_VOLS), "QQQ": bars(FTD_CLOSES, FLAT_VOLS)}
    r = bs.evaluate(pack(spy=735.0, qqq=655.0), macro(), {"bottom_state": "SELLING"}, NOW, b)
    assert r["state"] != "CONFIRMED-UPTREND"


def test_b4_needs_higher_volume_and_day_window_and_closed_bar(bs):
    # same +1.27% close on the same day but volume not higher -> not met
    b = {"SPY": bars(FTD_CLOSES, FLAT_VOLS), "QQQ": bars(FTD_CLOSES, FLAT_VOLS)}
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW, b)
    assert {x["row"]: x for x in r["rows"]}["B4"]["met"] is False and r["state"] == "NO-SIGNAL"
    # the +1.27% bar is today's partial bar: volume not final, never confirms intraday
    c = FTD_CLOSES[:9] + [716]
    v = FTD_VOLS[:9] + [120]
    b = {"SPY": bars(c, v, partial_last=True), "QQQ": bars(c, v, partial_last=True)}
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW, b)
    row = {x["row"]: x for x in r["rows"]}["B4"]
    assert row["met"] is False and "partial" in row["value"]
    # +1.29% on rally day 1 (too early) is not a follow-through day
    b = {"SPY": bars([710, 706, 700, 703, 712], [100] * 5), "QQQ": bars([710, 706, 700, 703, 712], [100] * 5)}
    assert bs._b4_symbol(b["SPY"], 712.0)[0] is None  # fewer than 6 completed bars: cannot decide
    c = [720, 715, 710, 706, 702, 700, 709]
    r = bs._b4_symbol(bars(c, [100, 100, 100, 100, 100, 100, 120]), 709.0)
    assert r[0] is False


def test_b4_without_bars_is_nodata_and_listed_missing(bs):
    r = bs.evaluate(pack(), macro(), {"bottom_state": "SELLING"}, NOW, {})
    row = {x["row"]: x for x in r["rows"]}["B4"]
    assert row["nodata"] is True and row["met"] is False
    assert any("B4" in m for m in r["missing_signals"]) and "B4" in r["not_computed"]
    assert r["state"] == "NO-SIGNAL" and any("undecidable" in x for x in r["reasons"])


def test_break_case_unchanged(bs):
    b = {"SPY": bars(FTD_CLOSES, FTD_VOLS), "QQQ": bars(FTD_CLOSES, FTD_VOLS)}
    r = bs.evaluate(pack(spy=725.0, qqq=640.0), macro(vix=29.0, vix3m=25.0, vix_prev=26.0, vix3m_prev=24.0),
                    {"bottom_state": "SELLING"}, NOW, b)
    assert r["state"] == "BREAK-CONFIRMED"


def test_prompt_describes_new_rules():
    if not PROMPT.exists():
        pytest.skip("prompt not found")
    t = PROMPT.read_text(encoding="utf-8")
    assert "never just contango + reclaim" in t and "B2 B4 B6" in t
