"""`earnings`: Nasdaq calendar rows, parsers, range rules, partial results, cache."""

import json

import pytest

from woden_data.sources import nasdaq
from woden_data.sources._util import parse_number

from ._sources_helpers import reply, unavailable
from .conftest import R

DAY = r"calendar/earnings\?date="


def two_days(web):
    web.add(DAY + "2026-10-13", reply("nasdaq_earnings_2026-10-13.json"))
    web.add(DAY, reply("nasdaq_earnings_empty.json"))


def test_earnings_rows_and_shape(web, run):
    two_days(web)
    code, out, err = run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    assert code == 0 and err is None and out["ok"] is True and out["warnings"] == []
    data = out["data"]
    assert data["source"] == "nasdaq_earnings" and data["asOf"] == "2026-10-10T12:00:00-04:00"
    assert (data["daysRequested"], data["daysFetched"], data["count"]) == (2, 2, 8)
    rows = {r["symbol"]: r for r in data["rows"]}
    assert rows["JPM"] == {
        "symbol": "JPM", "name": "J P Morgan Chase & Co", "date": "2026-10-13", "time": "BMO",
        "epsEstimate": 5.94, "numEstimates": 6, "lastYearEps": 5.07, "fiscalQuarter": "Sep/2026",
        "marketCap": 880976070000, "source": "nasdaq_earnings",
    }
    assert rows["AZZ"]["time"] == "AMC" and rows["UNTY"]["time"] == "unknown"
    assert rows["ARTW"]["epsEstimate"] is None  # empty string: null, never 0
    assert rows["FNGR"]["lastYearEps"] == -0.03  # ($0.03)
    assert rows["BMRA"]["lastYearEps"] is None  # N/A
    assert web.count(DAY) == 2
    assert web.calls[0]["headers"]["Accept"].startswith("application/json")


def test_parsers_for_money_and_time():
    cases = {"$1.23": 1.23, "($0.45)": -0.45, "-$2": -2, "N/A": None, "": None, "--": None,
             "$880,976,070,000": 880976070000, "6": 6}
    for text, want in cases.items():
        assert parse_number(text) == want, text
    with pytest.raises(ValueError):
        parse_number("about three")
    assert [nasdaq.time_code(t) for t in ("time-pre-market", "time-after-hours", "time-not-supplied", None, "x")] == [
        "BMO", "AMC", "unknown", "unknown", "unknown"]


def test_default_range_is_weekdays_from_today_plus_10_days(web, run):
    two_days(web)
    code, out, _ = run("earnings")  # Saturday 2026-10-10 New York
    assert code == 0 and out["data"]["from"] == "2026-10-10" and out["data"]["to"] == "2026-10-20"
    days = [c["query"]["date"] for c in web.calls]
    assert days == ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20"]


def test_range_and_argument_errors_are_usage_errors(web, run):
    for argv in (
        ("--from", "2026-10-20", "--to", "2026-10-12"),
        ("--from", "10/12/2026"),
        ("--symbols", "A B"),
    ):
        code, out, err = run("earnings", *argv)
        assert code == 2 and out is None and err["error"] == "usage", argv
    assert web.calls == []


def test_symbols_filter_and_not_in_range(web, run):
    two_days(web)
    code, out, _ = run("earnings", "--from", "2026-10-13", "--to", "2026-10-13", "--symbols", "jpm,GME,gs")
    data = out["data"]
    assert code == 0 and [r["symbol"] for r in data["rows"]] == ["JPM", "GS"]
    assert data["symbols"] == ["JPM", "GME", "GS"] and data["notInRange"] == ["GME"]


def test_a_failing_day_makes_the_result_partial(web, run):
    web.add(DAY + "2026-10-12", unavailable())
    web.add(DAY + "2026-10-13", reply("nasdaq_earnings_2026-10-13.json"))
    code, out, err = run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    assert code == 10 and err is None and out["ok"] is False and out["complete"] is False
    assert out["error"] == "partial_data" and out["data"]["count"] == 8 and out["data"]["daysFetched"] == 1
    assert out["missing"][0]["date"] == "2026-10-12" and "HTTP 503" in out["missing"][0]["reason"]
    assert web.count(DAY + "2026-10-12") == 3  # the call and 2 retries


def test_changed_shape_on_every_day_is_a_partial_result_not_an_error(web, run):
    web.add(DAY, R(200, json.dumps({"data": "gone", "status": {}})))
    code, out, err = run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    assert code == 10 and err is None and out["ok"] is False and out["complete"] is False
    assert out["data"]["rows"] == [] and out["data"]["daysFetched"] == 0
    assert [m["status"] for m in out["missing"]] == ["shape", "shape"] and "shape changed" in out["missing"][0]["reason"]


def test_each_day_is_cached_and_no_cache_forces_a_fetch(web, run):
    two_days(web)
    run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    _, out, _ = run("earnings", "--from", "2026-10-12", "--to", "2026-10-13")
    assert web.count(DAY) == 2 and out["data"]["cache"] == {
        "hit": True, "daysFromCache": 2, "daysFetched": 0, "oldestFetchedAt": "2026-10-10T12:00:00-04:00"}
    run("earnings", "--from", "2026-10-12", "--to", "2026-10-13", "--no-cache")
    assert web.count(DAY) == 4
