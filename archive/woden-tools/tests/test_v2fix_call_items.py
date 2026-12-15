"""v2 fix 11/24, call-build items 4 to 7. Offline: the readers of `woden_data.call.inputs` are replaced by plain functions.

4 next report date (never a past date; confirmed or estimated), 5 size cap by the bucket budget, 6 enough bars for the
2-year line, 7 implied move next to the last report moves (the L8 earnings block).
"""

import datetime as dt

from test_v2_l10_call import ACCOUNT, NOW, QUOTE, TODAY, live, spec  # noqa: F401  (live is a fixture)

from woden_data.call import build, history, inputs, render, reports, sizing
from woden_data.setups.series import Series

MSFT_SURPRISE = [
    {"fiscalQtrEnd": "Sep 2026", "dateReported": "2026-10-28"}, {"fiscalQtrEnd": "Jun 2026", "dateReported": "2026-07-29"},
    {"fiscalQtrEnd": "Mar 2026", "dateReported": "2026-04-29"}, {"fiscalQtrEnd": "Dec 2025", "dateReported": "2026-01-28"},
]


# ---- item 4: next report date ------------------------------------------------------------------------------------

def test_estimate_is_the_same_quarter_a_year_ago_plus_52_weeks():
    est = reports.estimate_from_history(MSFT_SURPRISE, TODAY)
    assert est["date"] == dt.date(2027, 1, 27) and "52 weeks" in est["basis"]  # 2026-01-28 + 364 days: a Wednesday again
    short = reports.estimate_from_history(MSFT_SURPRISE[:2], TODAY)  # no year-ago row: last report + 13 weeks
    assert short["date"] == dt.date(2026, 10, 28) + dt.timedelta(weeks=13) and "13 weeks" in short["basis"]


def test_a_past_etrade_date_is_never_the_next_report(live):
    live["quote"] = ({**QUOTE, "nextEarningDate": dt.date(2026, 10, 28)}, None)  # the MSFT case: E*TRADE is 27 days stale
    live["chart"] = (live["chart"][0], None)
    import pytest  # the estimate comes from the earnings history reader

    mp = pytest.MonkeyPatch()
    mp.setattr(inputs, "estimate_report_date", lambda *a: ({"date": dt.date(2027, 1, 27), "basis": "the same quarter a year ago, plus 52 weeks", "asOf": "x"}, None))
    try:
        call = build.build_call(None, spec(horizon_days=30), NOW)
    finally:
        mp.undo()
    r = call["events"]["report"]
    assert (r["date"], r["label"], r["where"]) == ("2027-01-27", "estimated", "after the window") and r["daysAway"] > 0
    assert "stale" not in r["where"] and "E*TRADE gave 2026-10-28 (past)" in r["note"]
    text = "\n".join(render.lines(call))
    assert "next report 2027-01-27 estimated" in text and "past (stale)" not in text


def test_the_stored_nasdaq_calendar_row_close_by_is_confirmed(live, monkeypatch):
    live["quote"] = ({**QUOTE, "nextEarningDate": dt.date(2026, 10, 28)}, None)
    row = {"date": dt.date(2026, 12, 8), "source": "calendar.json (nasdaq_earnings)", "asOf": "2026-11-24T07:01:18-06:00", "part": "AMC"}
    monkeypatch.setattr(inputs, "read_report_date", lambda *a: (row, None))
    r = build.build_call(None, spec(), NOW)["events"]["report"]
    assert (r["date"], r["label"], r["where"], r["time"]) == ("2026-12-08", "confirmed", "inside the hold", "AMC")


def test_two_sources_naming_the_same_day_are_confirmed_far_out_and_one_source_is_estimated(live, monkeypatch):
    far = dt.date(2027, 1, 12)  # 49 days: inside the Nasdaq day calendar reach, outside the 21-day announce window
    live["quote"] = ({**QUOTE, "nextEarningDate": far}, None)
    monkeypatch.setattr(inputs, "read_nasdaq_day", lambda ctx, sym, day: ({"source": "nasdaq_earnings", "time": "BMO"}, None))
    assert reports.resolve(None, "GME", TODAY, far, "x")[0]["label"] == "confirmed"
    monkeypatch.setattr(inputs, "read_nasdaq_day", lambda *a: (None, "no row"))
    one = reports.resolve(None, "GME", TODAY, far, "x")[0]
    assert one["label"] == "estimated" and "only" in one["basis"]


# ---- item 5: size by the bucket budget ---------------------------------------------------------------------------

def test_budget_caps_the_shares_and_the_binding_cap_is_named():
    # account 5000 -> a third = 1666.67; $1,040 held in growth -> room 626.67 -> 1 share at $494; the loss cap alone gives 4 (the MSFT case)
    free = sizing.share_size("growth", 494.0, 477.0, 5000.0, 3800.0)
    capped = sizing.share_size("growth", 494.0, 477.0, 5000.0, 3800.0, held=1040.0)
    assert free["caps"]["loss at the cut level"] == 4 and free["qty"] == 3 and free["binding"] == "bucket budget"  # no holdings: still a third = 3 shares
    assert capped["qty"] == 1 and capped["binding"] == "bucket budget" and capped["budget"]["room"] == 626.67
    assert capped["caps"] == {"loss at the cut level": 4, "bucket budget": 1, "settled cash less cushion": 7}
    full = sizing.share_size("growth", 494.0, 477.0, 5000.0, 3800.0, held=1700.0)  # the bucket is full
    assert full["qty"] == 0 and "budget" in full["note"]


def test_loss_cap_binds_when_it_is_the_smaller(live):
    call = build.build_call(None, spec(), NOW)  # GME at $27: the loss at the cut gives 50 shares, a third of $5,000 gives 61
    assert call["size"]["qty"] == 50 and call["size"]["binding"] == "loss at the cut level"
    assert "limited by loss at the cut level" in "\n".join(render.lines(call))


def test_holdings_of_other_buckets_do_not_count_and_untagged_stock_counts_as_growth():
    holds = [{"symbol": "GME", "kind": "stock", "value": 546.0}, {"symbol": "GME", "kind": "option", "value": 584.0},
             {"symbol": "KO", "kind": "stock", "value": 300.0}, {"symbol": "MSFT", "kind": "stock", "value": 494.0}]
    held, rows = build.bucket_held(holds, {"KO": "safe"}, "growth", "MSFT")
    assert held == 1040.0 and [r["symbol"] for r in rows] == ["GME", "MSFT"] and rows[0]["tagged"] is False  # KO is safe; the option is options
    assert build.bucket_held(holds, {"KO": "safe"}, "options", "MSFT", shares=False)[0] == 584.0
    assert build.bucket_held(holds, {"KO": "safe"}, "safe", "MSFT")[0] == 794.0  # KO + the MSFT shares being sized
    assert build.bucket_held(None, {}, "growth", "MSFT")[0] is None  # not read: the size says so


def test_the_call_uses_the_live_holdings(live, monkeypatch):
    live["account"] = ({**ACCOUNT, "accountValue": 5000.0, "holdings": [{"symbol": "AAA", "kind": "stock", "value": 1500.0}]}, None)
    call = build.build_call(None, spec(), NOW)  # room = 1666.67 - 1500 = 166.67 -> 6 shares at $27
    assert call["size"]["qty"] == 6 and call["size"]["binding"] == "bucket budget"
    text = "\n".join(render.lines(call))
    assert "bucket budget $1,666.67" in text and "held now $1,500.00" in text and "AAA has no bucket tag" in text


def test_option_premium_is_capped_by_the_options_bucket_budget():
    full = sizing.option_size(2.0, 0.9, 5000.0, 900.0, held=1500.0)  # room 166.67 < $200 premium
    assert full["contracts"] == 0 and full["binding"] == "bucket budget"
    ok = sizing.option_size(2.0, 0.9, 5000.0, 900.0, held=584.0)
    assert ok["contracts"] == 1 and ok["binding"] == "premium guide"


def test_a_zero_size_is_not_a_call_that_is_ready(live):
    live["account"] = ({**ACCOUNT, "accountValue": 5000.0, "holdings": [{"symbol": "AAA", "kind": "stock", "value": 1700.0}]}, None)
    call = build.build_call(None, spec(), NOW)
    assert call["size"]["qty"] == 0 and call["ready"] is False and "size" in call["missingForCall"]


# ---- item 6: bars for the 2-year line ----------------------------------------------------------------------------

def bars(n, start=dt.date(2021, 1, 4)):
    out, day, price = [], start, 100.0
    while len(out) < n:
        if day.weekday() < 5:
            price += 0.6 if len(out) % 7 else -1.2
            out.append({"date": day.isoformat(), "open": price, "high": price + 1, "low": price - 1, "close": price, "volume": 1.0})
        day += dt.timedelta(days=1)
    return out


def test_a_long_horizon_needs_more_than_500_bars_and_says_how_many():
    line = history.two_year_line(bars(500), True, 700)
    assert line["text"].startswith("not checked") and "500 daily bars" in line["text"] and "needed" in line["text"]


def test_cases_start_in_the_last_two_years_and_use_the_older_bars_as_lookback():
    rows = bars(1250)
    line = history.two_year_line(rows, True, 30)
    first_case = (dt.date.fromisoformat(rows[-1]["date"]) - dt.timedelta(days=730)).isoformat()
    assert line["cases"] > 20 and line["cases"] < 380 and first_case > rows[0]["date"]  # a 5-year set gives no more than the 2-year window holds


def test_the_longer_bars_come_from_the_same_bars_source_only_when_the_stored_rows_start_late(monkeypatch):
    two_years = bars(500, start=dt.date(2024, 12, 2))
    five_years = bars(1250)
    calls = []

    class Source:
        @staticmethod
        def fetch(ctx, symbol, range_):
            calls.append(range_)
            return type("B", (), {"rows": five_years})

    monkeypatch.setattr(inputs.sources, "get", lambda kind: Source)
    got, why = inputs.read_history(object(), "MSFT", two_years[:])
    assert why is None and calls == ["5y"] and len(got) == len([r for r in five_years if r["date"] <= two_years[-1]["date"]])
    rows_ok, _ = inputs.read_history(object(), "MSFT", five_years[:])
    assert rows_ok == five_years and calls == ["5y"]  # enough already: no second request


def test_a_failed_longer_read_keeps_the_rows_and_says_so(monkeypatch):
    class Source:
        @staticmethod
        def fetch(ctx, symbol, range_):
            raise RuntimeError("boom")

    monkeypatch.setattr(inputs.sources, "get", lambda kind: Source)
    rows = bars(500, start=dt.date(2024, 12, 2))
    got, why = inputs.read_history(object(), "MSFT", rows)
    assert got == rows and "longer daily bars failed" in why


def test_the_call_line_uses_the_longer_bars(live, monkeypatch):
    long_rows = bars(1250)
    monkeypatch.setattr(inputs, "read_history", lambda ctx, sym, rows: (long_rows, None))
    call = build.build_call(None, spec(horizon_days=300), NOW)  # h = 214 sessions: the 300 stored bars were too few
    assert call["history"]["cases"] > 0 and "only" not in call["history"]["text"] and call["scale"]["barRows"] == 1250


# ---- item 7: implied move next to the last report moves ----------------------------------------------------------

def series_with_reports(dates):
    rows = bars(1100, start=dt.date(2023, 1, 2))
    for d in dates:  # a 10% jump the day after each report date
        i = next(k for k, r in enumerate(rows) if r["date"] >= d)
        for r in rows[i + 1:]:
            r["close"] *= 1.10 if r is rows[i + 1] else 1.0
    return Series("MSFT", rows)


def test_merge_dates_takes_nasdaq_first_and_drops_a_second_filing_of_the_same_report():
    got = reports.merge_dates(["2026-10-28", "2026-07-29"], ["2026-10-28", "2026-08-05", "2026-04-29", "2026-01-28"], TODAY, 8)
    assert got == ["2026-10-28", "2026-07-29", "2026-04-29", "2026-01-28"]  # 08-05 is the same report as 07-29
    assert reports.merge_dates(["2026-12-08"], [], TODAY, 8) == []  # a future date is not a past report


def test_past_moves_are_the_larger_of_the_report_day_and_the_next_session():
    dates = ["2025-07-30", "2026-01-28"]
    past = reports.past_block(series_with_reports(dates), dates, "nasdaq_earnings_surprise")
    assert past["reports"] == 2 and 9.0 < past["avgPct"] < 11.0 and past["largestPct"] >= past["avgPct"]


def test_the_call_shows_the_implied_move_against_the_past_moves(live, monkeypatch):
    dates = ["2026-10-28", "2026-07-29", "2026-04-29", "2026-01-28", "2025-10-29", "2025-07-30", "2025-04-30", "2025-01-29"]
    series = series_with_reports(dates)
    past = reports.past_block(series, dates, "nasdaq_earnings_surprise + sec_8k_item_2.02")
    monkeypatch.setattr(inputs, "read_report_moves", lambda *a: ({"series": series, "past": past, "dates": dates}, None))
    straddle = {"ok": True, "source": "etrade", "asOf": "2026-11-24T09:00:00-06:00", "underlyingAsOf": "x", "price": 27.0, "expiry": "2026-12-11",
                "strike": 27.0, "callMid": 1.0, "putMid": 0.9, "straddleMid": 1.9, "impliedMovePct": 7.04, "iv": 0.6}
    monkeypatch.setattr(inputs, "read_straddle", lambda *a: (straddle, None))
    call = build.build_call(None, spec(), NOW)  # QUOTE: report 2026-12-08, inside the hold
    m = call["events"]["moves"]
    assert m["impliedMovePct"] == 7.04 and m["pastMoves"]["reports"] == 8 and m["impliedOverAvg"] < 1.0 and m["impliedReading"] == "options cheap for the event"
    text = "\n".join(render.lines(call))
    assert "Report moves (info): implied move 7.04%" in text and "last 8 report moves" in text
    assert "L8 earnings block is not live" not in text and not any("L8" in x for x in call["notChecked"])


def test_a_failed_straddle_still_shows_the_past_moves_and_says_what_is_missing(live, monkeypatch):
    dates = ["2026-10-28", "2026-07-29"]
    series = series_with_reports(dates)
    monkeypatch.setattr(inputs, "read_report_moves", lambda *a: ({"series": series, "past": reports.past_block(series, dates, "s"), "dates": dates}, None))
    monkeypatch.setattr(inputs, "read_straddle", lambda *a: (None, "straddle gave no usable reply (exit 6)"))
    call = build.build_call(None, spec(), NOW)
    text = "\n".join(render.lines(call))
    assert "implied move of this report not checked" in text and "last 2 report moves" in text
    assert any("E*TRADE straddle: straddle gave no usable reply" in x for x in call["notChecked"])


def test_no_past_report_dates_says_so_in_one_line(live):
    call = build.build_call(None, spec(), NOW)  # the fixture reader answers "offline"
    assert call["events"]["moves"] is None and any(x.startswith("implied move vs the last 8 report moves (past moves: offline") for x in call["notChecked"])
