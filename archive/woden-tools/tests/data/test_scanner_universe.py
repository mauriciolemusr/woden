"""`universe`: stream parse of options.txt, dedupe, footer time, sanity bounds, cache, added/removed."""

import pytest

from woden_data import cache as cache_module
from woden_data.errors import SourceError
from woden_data.sources import nasdaqtrader

from ._scanner_helpers import OPTIONS_URL, big_options, options_reply, scanner_text, sweb  # noqa: F401
from .conftest import R

SMALL = ["A", "AAPL", "BRK.B", "GME", "JPM", "NVDA"]


@pytest.fixture
def small_bounds(monkeypatch):
    monkeypatch.setattr(nasdaqtrader, "MIN_SYMBOLS", 3)
    monkeypatch.setattr(nasdaqtrader, "MAX_SYMBOLS", 50)


def test_universe_parses_dedupes_and_reads_the_footer(sweb, run, small_bounds):
    sweb.add(OPTIONS_URL, options_reply())
    code, out, err = run("universe")
    assert code == 0 and err is None
    data = out["data"]
    assert data["source"] == "nasdaqtrader_options"
    assert data["symbols"] == SMALL  # sorted, unique; "gme" folded; "BAD$" left out
    assert data["count"] == 6 and data["added"] is None and data["removed"] is None
    assert data["asOf"] == "2026-10-09T21:32:00-04:00"  # the footer time, New York
    assert data["fetchedAt"] == "2026-10-10T12:00:00-04:00"
    assert data["bytes"] == len(scanner_text("options_small.txt").encode()) and data["seconds"] >= 0
    assert data["cache"] == {"hit": False, "fetchedAt": "2026-10-10T12:00:00-04:00"}
    assert out["warnings"] == ["1 underlying symbol(s) with an unusual form were left out"]
    assert sweb.count() == 1 and sweb.calls[0]["host"] == "www.nasdaqtrader.com"
    assert sweb.calls[0]["headers"]["Accept"] == "text/plain, */*"


def test_universe_is_cached_and_count_only_hides_the_list(sweb, run, small_bounds, fake_clock):
    sweb.add(OPTIONS_URL, options_reply())
    run("universe")
    fake_clock.t = 6 * 86400  # 6 days later: still inside the 7 day TTL
    code, out, _ = run("universe", "--count-only")
    assert code == 0 and "symbols" not in out["data"] and out["data"]["count"] == 6
    assert out["data"]["cache"]["hit"] is True and sweb.count() == 1
    fake_clock.t = 8 * 86400  # past the TTL: fetched again
    run("universe")
    assert sweb.count() == 2
    run("universe", "--no-cache")  # --no-cache refreshes at once
    assert sweb.count() == 3


def test_added_removed_and_only_the_last_two_lists_are_kept(sweb, run, small_bounds):
    second = scanner_text("options_small.txt").replace("JPM|N|C|10/16/2026|300.000|JPM|JPMORGAN CHASE", "NEWC|N|C|10/16/2026|3.000|NEWC|NEW CO")
    third = second + "ZED|N|C|10/16/2026|1.000|ZED|ZED INC|N\nZOO|N|C|10/16/2026|1.000|ZOO|ZOO INC|N\n"
    sweb.add(OPTIONS_URL, options_reply(), R(200, second, "text/plain"), R(200, third, "text/plain"))
    run("universe")
    _, out, _ = run("universe", "--no-cache")
    assert (out["data"]["added"], out["data"]["removed"]) == (1, 1)  # NEWC in, JPM out
    _, out, _ = run("universe", "--no-cache")
    assert (out["data"]["added"], out["data"]["removed"]) == (2, 0)
    _, out, _ = run("universe")  # cache hit: the counts of the stored list are still reported
    assert out["data"]["cache"]["hit"] is True and (out["data"]["added"], out["data"]["removed"]) == (2, 0)
    with cache_module.Cache() as cache:
        assert cache.conn.execute("SELECT COUNT(*) FROM universe").fetchone()[0] == 2


def test_sanity_bounds_exit_6_and_the_old_list_stays(sweb, run):
    sweb.add(OPTIONS_URL, R(200, big_options(2500), "text/plain"), R(200, big_options(1999), "text/plain"),
             R(200, big_options(10001), "text/plain"))
    code, out, _ = run("universe", "--count-only")
    assert code == 0 and out["data"]["count"] == 2500  # inside 2,000 to 10,000
    for _ in range(2):  # too few, then too many
        code, out, err = run("universe", "--no-cache", "--count-only")
        assert code == 6 and out is None and err["error"] == "source_error"
        assert "the cached list is kept" in err["reason"]
    code, out, _ = run("universe", "--count-only")
    assert code == 0 and out["data"]["count"] == 2500 and out["data"]["cache"]["hit"] is True


def test_header_columns_by_name_test_flag_and_shape_errors(sweb, run, small_bounds):
    head = "Root Symbol|Test Option|Options Type|Underlying Symbol|Pending"
    parsed = nasdaqtrader.parse_lines(
        [head, "X|N|C|XYZ|N", "X|Y|C|TESTSYM|N", "X|N|C|ABC|N", "File Creation Time: 10092026 21:32"]
    )
    assert sorted(parsed.symbols) == ["ABC", "XYZ"] and parsed.skipped_test == 1 and parsed.test_column == "Test Option"
    assert parsed.short_rows == 0 and parsed.file_time.isoformat() == "2026-10-09T21:32:00-04:00"
    assert nasdaqtrader.parse_lines(["Underlying Symbol", "ABC", "File Creation Time: soon"]).file_time is None
    with pytest.raises(SourceError):  # most rows are shorter than the header: the shape changed
        nasdaqtrader.parse_lines([head, "short|row", "short|row2"])
    sweb.add(OPTIONS_URL, R(200, "Root|Strike\nA|1\n", "text/plain"))  # no Underlying Symbol column
    code, _, err = run("universe")
    assert code == 6 and "header" in err["reason"]
    sweb.routes.clear()
    sweb.add(OPTIONS_URL, R(200, scanner_text("options_small.txt").replace("File Creation Time: 1009202621:32", "File Creation Time: ??"), "text/plain"))
    code, out, _ = run("universe", "--count-only")  # an unreadable footer time: fetch time and a warning
    assert code == 0 and out["data"]["asOf"] == out["data"]["fetchedAt"]
    assert any("creation time" in w for w in out["warnings"])


def test_universe_http_errors_use_the_core_exit_codes(sweb, run, small_bounds):
    sweb.add(OPTIONS_URL, R(503, "down", "text/plain"))
    code, _, err = run("universe")
    assert code == 5 and err["error"] == "source_unavailable"
    sweb.routes.clear()
    sweb.add(OPTIONS_URL, R(302, "", "text/html", {"Location": "https://evil.example/options.txt"}))
    code, _, err = run("universe")
    assert code == 6 and err["error"] == "host_not_allowed"
