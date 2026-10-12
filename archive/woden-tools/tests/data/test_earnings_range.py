"""`earnings` over any range: stitching, per-day cache life, deadline sizing, shape mismatch."""

import json
from datetime import date, datetime, timedelta

from woden_data import cli, output
from woden_data.commands import earnings
from woden_data.sources import nasdaq

from .conftest import R

DAY = r"calendar/earnings\?date="
NVDA_DAYS = {"2026-06-17", "2026-08-26"}


def day_body(rows) -> str:
    return json.dumps({"data": {"rows": rows}, "status": {"rCode": 200}})


def item(symbol, **extra):
    row = {
        "symbol": symbol, "name": f"{symbol} Inc", "time": "time-pre-market", "epsForecast": "$1.00",
        "noOfEsts": "3", "lastYearEPS": "$0.90", "fiscalQuarterEnding": "Sep/2026", "marketCap": "$1,000",
    }
    row.update(extra)
    return row


def history(call):
    """One filler row each day; NVDA reports on two days."""
    day = call["query"]["date"]
    rows = [item("FILL")] + ([item("NVDA")] if day in NVDA_DAYS else [])
    return R(200, day_body(rows))


def test_120_day_range_is_one_call_and_rows_are_stitched_in_date_order(web, run):
    web.add(DAY, history)
    code, out, err = run("earnings", "--from", "2026-06-01", "--to", "2026-09-28")
    assert (code, err) == (0, None)
    assert earnings.weekday_count(date(2026, 6, 1), date(2026, 9, 28)) == 86
    data = out["data"]
    assert (data["daysRequested"], data["daysFetched"], data["requests"]) == (86, 86, 86)
    dates = [r["date"] for r in data["rows"]]
    assert dates == sorted(dates) and data["count"] == 88
    assert data["seconds"] >= 85 and data["skippedRows"] == {}
    assert web.count(DAY) == 86


def test_symbols_keeps_one_ticker_history_across_months(web, run):
    web.add(DAY, history)
    code, out, _ = run("earnings", "--symbols", "nvda", "--from", "2026-06-01", "--to", "2026-09-28")
    data = out["data"]
    assert code == 0 and [(r["symbol"], r["date"]) for r in data["rows"]] == [
        ("NVDA", "2026-06-17"), ("NVDA", "2026-08-26")]
    assert data["notInRange"] == []


def test_settled_days_live_30_days_and_recent_days_6_hours(web, run, fake_clock):
    web.add(DAY, R(200, day_body([item("OLD")])))
    old, recent = "2026-08-10", "2026-10-08"  # 61 days and 2 days before the fake today
    run("earnings", "--from", old, "--to", old)
    run("earnings", "--from", recent, "--to", recent)
    assert web.count(DAY) == 2
    fake_clock.t += 5 * 3600
    run("earnings", "--from", old, "--to", old)
    run("earnings", "--from", recent, "--to", recent)
    assert web.count(DAY) == 2  # 5 h: both from the cache
    fake_clock.t += 2 * 3600
    run("earnings", "--from", old, "--to", old)
    run("earnings", "--from", recent, "--to", recent)
    assert web.count(DAY + old) == 1 and web.count(DAY + recent) == 2  # 7 h: only the recent day is fetched again
    fake_clock.t += 20 * 86400
    run("earnings", "--from", old, "--to", old)
    assert web.count(DAY + old) == 1  # 20 days: still cached
    fake_clock.t += 11 * 86400
    run("earnings", "--from", old, "--to", old)
    assert web.count(DAY + old) == 2  # 31 days: expired


def test_a_reply_stored_before_the_day_settled_does_not_get_the_long_life():
    ny = output.NY
    day, today = date(2026, 9, 1), date(2026, 9, 20)
    now = datetime(2026, 9, 20, 12, tzinfo=ny)
    ttl = nasdaq.ttl_for(day, today, now)
    stored_early = datetime(2026, 8, 25, 12, tzinfo=ny)  # a week before the day: may be a projection
    stored_late = datetime(2026, 9, 9, 12, tzinfo=ny)  # after day + 7 days
    assert (now - stored_early).total_seconds() >= ttl
    assert (now - stored_late).total_seconds() < ttl
    assert nasdaq.ttl_for(date(2026, 9, 18), today, now) == nasdaq.TTL  # recent day: 6 h


def test_the_deadline_grows_with_the_range_and_an_explicit_timeout_wins():
    commands, _ = cli.discover()
    parser = cli.build_parser(commands)
    assert parser.parse_args(["earnings"]).timeout == 90.0
    assert parser.parse_args(["earnings", "--from", "2026-10-12", "--to", "2026-10-16"]).timeout == 90.0
    long = parser.parse_args(["earnings", "--from", "2025-04-01", "--to", "2026-10-10"])
    weekdays = earnings.weekday_count(date(2025, 4, 1), date(2026, 10, 10))
    assert long.timeout == earnings.sized_timeout(weekdays) and long.timeout > 500
    assert parser.parse_args(["earnings", "--to", "2027-03-01"]).timeout > 90  # --from is today
    for argv in (["--timeout", "5000", "--from", "2025-04-01"], ["--from", "2025-04-01", "--timeout", "5000"]):
        assert parser.parse_args(["earnings", *argv]).timeout == 5000.0


def test_the_watchdog_follows_the_sized_deadline(web, run, monkeypatch):
    seen = []

    class Recorder:
        def __init__(self, seconds, *a, **k):
            seen.append(seconds)

        def start(self):
            pass

        def disarm(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(cli, "Watchdog", Recorder)
    web.add(DAY, R(200, day_body([])))
    run("earnings", "--from", "2025-01-01", "--to", "2026-01-30", "--timeout", "40")  # explicit, later: it wins
    assert seen[-1] == 43.0
    weekdays = earnings.weekday_count(date(2025, 1, 1), date(2025, 6, 30))
    run("earnings", "--from", "2025-01-01", "--to", "2025-06-30", "--timeout", "9999")
    assert seen[-1] == 9999.0 + 3.0
    run("earnings", "--from", "2025-01-01", "--to", "2025-06-30")
    assert seen[-1] == earnings.sized_timeout(weekdays) + 3.0 and seen[-1] > 93.0


def test_a_near_deadline_stops_new_days_and_returns_the_rest_as_missing(web, run):
    web.add(DAY, history)
    code, out, err = run("earnings", "--from", "2026-09-01", "--to", "2026-09-30", "--timeout", "12")
    assert code == 10 and err is None and out["complete"] is False
    data = out["data"]
    assert data["daysRequested"] == 22 and 0 < data["daysFetched"] < 22
    left = [m for m in out["missing"] if m["status"] == "deadline"]
    assert len(left) == 22 - data["daysFetched"] and len(left) == len(out["missing"])
    assert left[0]["date"] > data["rows"][-1]["date"]
    assert any("deadline near" in w for w in out["warnings"])
    # the days done are cached, so a second call carries on
    code, again, _ = run("earnings", "--from", "2026-09-01", "--to", "2026-09-30", "--timeout", "40")
    assert code == 0 and again["data"]["cache"]["daysFromCache"] == data["daysFetched"]


def test_a_bad_row_is_skipped_and_counted_but_the_day_stays(web, run):
    rows = [item("GOOD"), {"name": "no symbol"}, "text", {"symbol": 5}, {"symbol": "  "}, item("ALSO", noOfEsts="inf")]
    web.add(DAY, R(200, day_body(rows)))
    code, out, err = run("earnings", "--from", "2026-10-13", "--to", "2026-10-13")
    assert (code, err) == (0, None)
    data = out["data"]
    assert [r["symbol"] for r in data["rows"]] == ["GOOD", "ALSO"] and data["rows"][1]["numEstimates"] is None
    assert data["skippedRows"] == {"2026-10-13": 4}
    assert any("skipped 4 row(s)" in w for w in out["warnings"])


def test_one_day_with_a_changed_shape_goes_to_missing_and_the_others_return(web, run):
    web.add(DAY + "2026-10-12", R(200, json.dumps({"status": {"rCode": 400}, "data": None})))
    web.add(DAY + "2026-10-13", R(200, "<html>maintenance</html>", "text/html"))
    web.add(DAY + "2026-10-14", R(200, day_body("not a list")))
    web.add(DAY, R(200, day_body([item("OK")])))
    code, out, err = run("earnings", "--from", "2026-10-12", "--to", "2026-10-15")
    assert (code, err) == (10, None) and out["ok"] is False and out["error"] == "partial_data"
    assert out["data"]["count"] == 1 and out["data"]["daysFetched"] == 1
    assert [(m["date"], m["status"]) for m in out["missing"]] == [
        ("2026-10-12", "shape"), ("2026-10-13", "shape"), ("2026-10-14", "shape")]
    assert "not JSON" in out["missing"][1]["reason"] and "shape changed" in out["missing"][0]["reason"]
    run("earnings", "--from", "2026-10-12", "--to", "2026-10-12")  # a shape-failed reply is never cached
    assert web.count(DAY + "2026-10-12") == 2


def test_every_day_with_a_changed_shape_still_prints_the_envelope(web, run):
    web.add(DAY, R(200, json.dumps({"unexpected": True})))
    code, out, err = run("earnings", "--symbols", "NVDA", "--from", "2026-10-12", "--to", "2026-10-14")
    assert (code, err) == (10, None)
    assert out["ok"] is False and out["complete"] is False and out["data"]["rows"] == []
    assert out["data"]["notInRange"] == ["NVDA"]
    assert len(out["missing"]) == 3 and {m["status"] for m in out["missing"]} == {"shape"}


def test_every_day_failing_on_the_network_or_5xx_still_raises_the_first_error(web, run):
    web.add(DAY, R(503, "down", "text/plain"))
    code, out, err = run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    assert code == 5 and out is None and err["error"] == "source_unavailable"
    web.routes.clear()  # shape on one day and 5xx on the other, no success: still an error
    web.add(DAY + "2026-10-12", R(200, json.dumps({"data": "gone"})))
    web.add(DAY + "2026-10-13", R(503, "down", "text/plain"))
    code, out, err = run("earnings", "--no-cache", "--from", "2026-10-12", "--to", "2026-10-13")
    assert code == 5 and out is None


def test_the_weekday_limit_is_800(web, run):
    start = date(2026, 1, 5)  # a Monday
    last_ok = start + timedelta(days=7 * 160 - 3)  # Friday of week 160: 800 weekdays
    over = last_ok + timedelta(days=3)  # the next Monday: 801
    assert earnings.weekday_count(start, last_ok) == 800 and earnings.weekday_count(start, over) == 801
    code, out, err = run("earnings", "--from", start.isoformat(), "--to", over.isoformat())
    assert code == 2 and out is None and err["error"] == "usage" and "800" in err["reason"]
    assert web.calls == []
