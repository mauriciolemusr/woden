"""Lane v2-L8: the setup rules, the 2-year line, the rank score, the hot list, the earnings helpers. Offline, synthetic bars."""

import json
import random
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from woden_data.setups import earn, history, rank, rules, store, universe
from woden_data.setups.market import Market
from woden_data.setups.series import Series

# ---- synthetic bars ----------------------------------------------------------


def day_list(n):
    d, out = date(2025, 1, 1), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def mk(sym, closes, highs=None, lows=None, vols=None):
    ds = day_list(len(closes))
    rows = [
        {
            "date": ds[i], "open": closes[i - 1] if i else c, "high": highs[i] if highs else c * 1.01,
            "low": lows[i] if lows else c * 0.99, "close": c, "volume": vols[i] if vols else 1_000_000,
        }
        for i, c in enumerate(closes)
    ]
    return Series(sym, rows)


def walk(n, start, drift, seed, vol=0.01):
    r, c, out = random.Random(seed), start, []
    for _ in range(n):
        c *= 1 + drift + r.gauss(0, vol)
        out.append(c)
    return out


def flat(n, v, amp=0.004, seed=1):
    r = random.Random(seed)
    return [v * (1 + r.uniform(-amp, amp)) for _ in range(n)]


def market_for(target, n, spy_drift=0.0006):
    uni = {target.symbol: target}
    for k in range(30):  # 30 filler names so RS63 has a universe to rank against
        uni[f"F{k}"] = mk(f"F{k}", walk(n, 50 + k, random.Random(k).uniform(-0.0002, 0.001), k))
    spy = mk("SPY", walk(n, 400, spy_drift, 999, 0.006))
    return Market(uni, spy, {})


def flags_of(series, extras=None, ids=None, drift=0.0006):
    m = market_for(series, series.n, drift)
    return rules.evaluate(series, series.n - 1, m, extras or rules.Extras(), ids=ids), m


# ---- rules -------------------------------------------------------------------


def test_fourteen_rules_each_with_side_bucket_horizon():
    ids = [r["id"] for r in rules.RULES]
    assert ids == ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "G1", "G2", "G3", "S1", "S2", "S3"]
    assert {r["bucket"] for r in rules.RULES} == {"aggressive", "growth", "safe"}
    assert all(r["side"] in ("put", "call", "put/call", "shares") and r["horizon"] for r in rules.RULES)


def test_a1_downtrend_gives_a_put_with_cut_above_sma20_and_target_below_close():
    closes = [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(300)]
    s = mk("DOWN", closes)
    found, _ = flags_of(s, ids={"A1"})
    assert [f["setup"] for f in found] == ["A1"]
    f = found[0]
    assert (f["side"], f["direction"], f["bucket"]) == ("put", "down", "aggressive")
    assert f["cut"] > s.c[-1] and f["target"] < s.c[-1]
    assert f["cut"] == pytest.approx(s.sma20[-1] + 0.5 * s.atr[-1], abs=1e-3)
    assert f["notChecked"] == ["sector fund below SMA50"]  # no sector fund given: said, not hidden
    assert f["entry"] == {"type": "below", "level": s.l[-1]}


def test_a1_does_not_fire_in_an_uptrend():
    s = mk("UP", [50 * 1.0025**k for k in range(300)])
    found, _ = flags_of(s)
    assert not [f for f in found if f["side"] == "put"]


def test_a3_retest_is_never_the_break_day_and_cut_sits_above_the_broken_level():
    n = 260
    vols = [1_000_000] * n
    vols[n - 6] = 3_000_000
    s = mk("RETEST", flat(n - 6, 100) + [90, 93, 95, 97, 98.2, 98.6], vols=vols)
    found, _ = flags_of(s, ids={"A3"})
    assert len(found) == 1 and found[0]["facts"]["breakDate"] == s.dates[n - 6]
    assert found[0]["cut"] > found[0]["facts"]["brokenLevel"] and found[0]["target"] < s.c[-1]
    # the break day itself: the same bars cut at the break bar give no flag
    cut_bars = mk("BREAKDAY", flat(n - 6, 100) + [90], vols=vols[: n - 5])
    assert not flags_of(cut_bars, ids={"A3"})[0]


def test_g3_breakout_on_volume_gives_shares_with_target_above_the_level():
    n = 260
    closes = flat(n - 1, 100) + [105.0]
    highs, lows = [x * 1.003 for x in closes], [x * 0.997 for x in closes]
    highs[-1], lows[-1] = 105.3, 102.0
    vols = [1_000_000] * (n - 1) + [3_000_000]
    found, _ = flags_of(mk("BRK", closes, highs, lows, vols), ids={"G3"})
    assert len(found) == 1 and found[0]["side"] == "shares"
    assert found[0]["target"] > found[0]["facts"]["breakout"] > found[0]["cut"]
    assert found[0]["leaderRoute"]["side"] == "call"


def test_a5_drift_after_a_gap_holds_and_the_side_follows_the_gap():
    n = 260
    s = mk("GAP", flat(n - 2, 100, 0.002) + [110.0, 108.0])
    up = rules.Extras(reaction_day1=s.dates[n - 2], past_moves=[0.04, 0.05])
    f = flags_of(s, up, ids={"A5"})[0][0]
    assert (f["side"], f["cut"]) == ("call", pytest.approx(s.c[n - 3]))
    assert flags_of(s, rules.Extras(reaction_day1=s.dates[n - 2]), ids={"A5"})[0][0]["notChecked"]  # no past moves: named
    assert not flags_of(s, rules.Extras(reaction_day1=s.dates[n - 2], past_moves=[0.09, 0.09]), ids={"A5"})[0]  # 1.5x test fails


def test_a6_needs_a_report_in_5_to_12_sessions_and_iv_rv_at_or_below_1_3():
    s = mk("RUNUP", [50 * 1.0025**k for k in range(260)])
    ok = flags_of(s, rules.Extras(earn_sessions=8, iv_rv=1.1), ids={"A6"}, drift=0.0004)[0]
    assert len(ok) == 1 and ok[0]["cut"] == pytest.approx(s.sma20[-1], abs=1e-3)
    assert not flags_of(s, rules.Extras(earn_sessions=8, iv_rv=1.5), ids={"A6"}, drift=0.0004)[0]
    assert not flags_of(s, rules.Extras(earn_sessions=20, iv_rv=1.1), ids={"A6"}, drift=0.0004)[0]
    assert flags_of(s, rules.Extras(earn_sessions=8), ids={"A6"}, drift=0.0004)[0][0]["notChecked"]


def test_s1_first_close_above_the_10_day_high_after_a_deep_low():
    closes = [200 - 0.4 * k for k in range(240)]
    closes += [closes[-1] * (1 + 0.002 * (-1) ** k) for k in range(50)]
    closes += [closes[-1] * 0.995] * 9 + [closes[-1] * 1.03]
    found, _ = flags_of(mk("BASE", closes), ids={"S1"})
    assert len(found) == 1 and found[0]["bucket"] == "safe"
    assert any("free cash flow" in x for x in found[0]["notChecked"])


# ---- 2-year line --------------------------------------------------------------


def test_history_line_counts_cases_and_flips_the_sign_for_puts():
    # A1 shape on 300 bars: a put made money when the price kept falling
    closes = [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(360)]
    s = mk("DOWNH", closes)
    m = market_for(s, s.n)
    lines = history.run({"DOWNH": s}, m, {}, ids=["A1"])
    line = lines["A1"]
    assert line["cases"] > 0 and line["winPct"] == 100.0 and line["avgPct"] > 0
    assert line["distinctDays"] == line["cases"]
    assert "cases" in line["text"] and "made money" in line["text"]


def test_history_marks_rules_with_no_price_only_history_and_rank_bonus_needs_60_cases():
    lines = history.run({}, market_for(mk("X", flat(300, 10)), 300), {}, ids=["A5", "A6", "A8", "S2"])
    assert all(lines[k]["cases"] == 0 and "no price-only history" in lines[k]["text"] for k in ("A5", "A6", "A8", "S2"))
    assert history.rank_bonus({"cases": 60, "winPct": 55.0}) and not history.rank_bonus({"cases": 59, "winPct": 80.0})
    assert not history.rank_bonus({"cases": 400, "winPct": 54.9})


# ---- rank ---------------------------------------------------------------------


def test_rank_score_parts_and_order_with_his_ask_first():
    closes = [200 - 0.25 * k + (1.2 if k % 2 else 0) for k in range(300)]
    s = mk("DOWN", closes)
    found, m = flags_of(s, ids={"A1"})
    date_ = s.dates[-1]
    lines = {"A1": {"cases": 100, "winPct": 60.0}}
    read = {"side": "down", "source": "test"}
    out = rank.score_flags(
        list(found), m=m, series={"DOWN": s}, date=date_, read=read, sector_of={"DOWN": "XLK"}, ranks=[], history=lines,
        watch_held={"DOWN"}, asked=[], earn_sessions={"DOWN": 3},
    )
    labels = {p["input"] for p in out[0]["scoreParts"]}
    assert {"side fits the market read", "RS63 in the right 20%", "watchlist or held name",
            "catalyst with a date inside the horizon"} <= labels
    assert "2-year line: 55% or more made money on 60 cases or more" in labels
    assert out[0]["score"] == sum(p["points"] for p in out[0]["scoreParts"])
    assert "intraday trigger confirmed today" in out[0]["scoreMissing"]  # MISSING is named, not zero
    asked = rank.score_flags(
        list(found), m=m, series={"DOWN": s}, date=date_,
        read=read, sector_of={}, ranks=[], history={}, watch_held=set(), asked=["down"], earn_sessions={},
    )
    assert asked[0]["asked"] is True and asked[0]["rank"] == 1


# ---- hot list -----------------------------------------------------------------


def test_hot_list_caps_at_20_adds_reporters_and_drops_names_after_5_sessions():
    flags = [{"symbol": f"N{k:02d}", "setup": "A1", "side": "put", "score": 30 - k} for k in range(30)]
    reporters = [{"symbol": "RPT", "date": "2026-11-25", "time": "AMC", "sessions": 2}]
    hot = store.update_hot({}, "2026-11-23", flags, reporters)
    assert len(hot) == 20 and "RPT" in hot and hot["N00"]["lastFlagDate"] == "2026-11-23"
    assert hot["RPT"]["reasons"] == ["reports in 2 sessions"]
    prev = {"OLD": {"firstDate": "2026-11-10", "lastFlagDate": "2026-11-13", "reasons": ["flag A1"]},
            "FRESH": {"firstDate": "2026-11-10", "lastFlagDate": "2026-11-16", "reasons": ["flag A1"]}}
    nxt = store.update_hot(prev, "2026-11-23", [], [])
    assert "FRESH" in nxt and nxt["FRESH"]["sessionsLeft"] == 0 and "OLD" not in nxt  # FRESH is 5 sessions old: kept; OLD is 6: gone


# ---- earnings helpers ----------------------------------------------------------

STRADDLE = json.dumps({
    "ok": True, "command": "straddle", "data": {
        "symbol": "BBY", "underlying": {"asOf": "2026-11-22T19:59:15-05:00", "price": 97.0},
        "expiry": {"date": "2026-11-27"}, "atm": {"strike": 97.0},
        "call": {"mid": 4.15, "iv": 1.04356}, "put": {"mid": 4.2, "iv": 1.04356},
        "straddle": {"asOf": "2026-11-23T16:00:00-05:00", "mid": 8.35, "impliedMovePct": 8.61},
    }, "warnings": [],
})


def test_implied_move_from_the_straddle_matches_the_hand_check():
    st = earn.parse_straddle(STRADDLE)
    assert st["ok"] and st["impliedMovePct"] == 8.61
    assert earn.recompute_implied(st["price"], st["callMid"], st["putMid"]) == pytest.approx(st["impliedMovePct"], abs=0.01)
    assert earn.parse_straddle("not json")["ok"] is False
    assert earn.recompute_implied(97.0, None, 4.2) is None  # a missing leg gives None, never 0


def test_earnings_block_row_marks_missing_and_reads_implied_against_past_moves():
    s = mk("BBY", flat(260, 97))
    cal = {"symbol": "BBY", "name": "Best Buy", "date": "2026-11-24", "time": "BMO"}
    past = {"moves": [], "reports": 4, "avgPct": 8.16, "largestPct": 15.8}
    row = earn.block_row(cal, s, 1, past, earn.parse_straddle(STRADDLE), date(2026, 11, 24), {})
    assert row["impliedOverAvg"] == 1.06 and row["impliedReading"] == "options fair" and row["dateAgrees"] is True
    bare = earn.block_row(cal, s, 1, None, None, None, {})
    assert bare["impliedMovePct"] == "MISSING" and bare["etradeNextDate"] == "MISSING" and bare["ivOverRealized"] == "MISSING"


def test_session_count_and_day1_follow_the_report_time():
    assert earn.sessions_between(date(2026, 11, 20), date(2026, 11, 24)) == 2  # Fri -> Tue
    dates = ["2026-11-23", "2026-11-24", "2026-11-25"]
    assert earn.day1_date("2026-11-24", "BMO", dates) == "2026-11-24"
    assert earn.day1_date("2026-11-24", "AMC", dates) == "2026-11-25"


# ---- universe -------------------------------------------------------------------


def test_core_universe_filters_price_dollar_volume_option_list_and_funds():
    liq = {
        "OK": {"lastDate": "2026-11-23", "close": 50.0, "dollarVolume": 5e7, "sessions": 20},
        "CHEAP": {"lastDate": "2026-11-23", "close": 5.0, "dollarVolume": 5e7, "sessions": 20},
        "THIN": {"lastDate": "2026-11-23", "close": 50.0, "dollarVolume": 1e6, "sessions": 20},
        "NOOPT": {"lastDate": "2026-11-23", "close": 50.0, "dollarVolume": 5e7, "sessions": 20},
        "FUND": {"lastDate": "2026-11-23", "close": 50.0, "dollarVolume": 5e7, "sessions": 20},
        "DEAD": {"lastDate": "2026-09-01", "close": 50.0, "dollarVolume": 5e7, "sessions": 20},
    }
    types = {k: "EQUITY" for k in liq} | {"FUND": "ETF"}
    core = universe.build_core(liq, types, {"OK", "CHEAP", "THIN", "FUND", "DEAD"}, "2026-11-23")
    assert core["members"] == ["OK"] and core["passing"] == 1
    reasons = universe.compose(["OK"], ["WL", "OK"], ["HELD"], ["RPT"], [])
    assert reasons["OK"] == ["watchlist", "core"] and reasons["HELD"] == ["held"]
