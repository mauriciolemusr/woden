"""`card`: one envelope, block statuses, the earnings lookup (endpoint, calendar scan, E*TRADE compare), Reddit, chart, size."""

import argparse
import json
import sys

import pytest

from woden_data import cache as cache_module
from woden_data import cardparts, cli, config, etrade_bridge, scoring
from woden_data.commands import card

from ._card_helpers import (  # noqa: F401
    DAY, calendar_row, card_routes, card_text, day_reply, etrade_world, quote_reply, sequential,
)
from ._scanner_helpers import STOCKTWITS, source_text, sweb, write_list  # noqa: F401
from .conftest import R

BLOCKS = ["price", "technicals", "score", "earnings", "news", "sentiment"]


@pytest.fixture(autouse=True)
def no_real_keyring(monkeypatch):
    """No test reads the real keyring: the default is an empty one (`etrade_world` fills its own)."""
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda service, name: None)


def run_card(run, *extra, symbol="NVDA"):
    return run("card", symbol, *extra)


def longest_list(value) -> int:
    if isinstance(value, list):
        return max([len(value), *(longest_list(v) for v in value)])
    if isinstance(value, dict):
        return max([0, *(longest_list(v) for v in value.values())])
    return 0


def without_footprint(printed: dict) -> int:
    """Length of the compact JSON of the envelope without data.footprint."""
    printed["data"].pop("footprint")
    return len(json.dumps(printed, ensure_ascii=True, separators=(",", ":")))


# ---- envelope, size, score ---------------------------------------------------------------------


def test_default_card_envelope_blocks_and_statuses(sweb, sequential, run):
    card_routes(sweb)
    code, out, err = run_card(run)
    assert code == 0 and err is None and out["ok"] is True and out["command"] == "card" and "missing" not in out
    data = out["data"]
    assert list(data) == ["symbol", "asOf", *BLOCKS, "footprint"] and data["symbol"] == "NVDA"
    assert [data[b]["status"] for b in BLOCKS] == ["ok"] * 6
    for name in BLOCKS:
        assert data[name]["source"] and "asOf" in data[name], name
    assert "chart" not in data
    assert data["price"]["date"] == "2026-10-09" and data["price"]["range52w"]["high"] is not None
    assert data["technicals"]["source"] == "yahoo_chart" and data["technicals"]["sma"]["20"] is not None
    assert data["sentiment"]["apewisdom"]["status"] == "ok" and data["sentiment"]["stocktwits"]["status"] == "ok"
    assert data["sentiment"]["reddit"]["status"] == "skipped" and data["sentiment"]["reddit"]["reason"] == "not_requested"
    etrade = data["earnings"]["etrade"]
    assert etrade == {"status": "skipped", "source": "etrade_quotes", "reason": "no_live_token", "tokenState": "NO_TOKEN"}
    assert any("SKIPPED" in w and "reddit" in w for w in out["warnings"])
    hosts = {c["host"] for c in sweb.calls}
    assert "www.reddit.com" not in hosts and "api.etrade.com" not in hosts


def test_no_full_bar_list_and_size_under_the_target(sweb, sequential, run, capsys):
    card_routes(sweb, "GME", endpoint="earnings_date_gme.json")
    code, out, _ = run_card(run, symbol="GME")
    assert code == 0
    assert len(json.dumps(out, separators=(",", ":"))) < 12000
    assert longest_list(out["data"]) <= 10  # no list of bars, closes or volumes anywhere
    bars = out["data"]["technicals"]["bars"]
    assert set(bars) == {"count", "firstDate", "lastDate"} and bars["count"] > 200
    assert set(out["data"]["price"]) == {
        "source", "status", "asOf", "date", "close", "prevClose", "changePct", "lastPrice", "range52w", "partialLastBar", "cache"}


def test_score_block_equals_scoring_and_screen(sweb, sequential, run, tmp_path):
    card_routes(sweb, "GME", endpoint="earnings_date_gme.json")
    _, out, _ = run_card(run, symbol="GME")
    block = out["data"]["score"]
    again = scoring.score(block["inputs"])  # nothing is rounded away for this symbol: no baseline yet
    assert (block["total"], block["maxAvailable"], block["components"]) == (again["total"], again["maxAvailable"], again["components"])
    assert (block["total"], block["maxAvailable"], block["scoredComponents"]) == (5, 5, 4)
    assert {c["name"]: c["status"] for c in block["components"]}["mentions"] == "not_available"
    code, shot, _ = run("screen", "--from-list", write_list(tmp_path, ["GME"]))  # the same symbol through `screen`
    row = shot["data"]["rows"][0]
    assert (row["total"], row["maxAvailable"], row["components"]) == (block["total"], block["maxAvailable"], block["components"])
    assert row["inputs"] == block["inputs"]


def test_card_does_not_write_the_mention_store(sweb, sequential, run):
    card_routes(sweb, "GME", endpoint="earnings_date_gme.json")
    run_card(run, symbol="GME")
    store = cache_module.Cache()
    try:
        assert store.mention_stats("2000-01-01", "2100-01-01") == {}
    finally:
        store.close()


def test_news_block_is_small_and_has_no_query_strings(sweb, sequential, run):
    card_routes(sweb, "GME", endpoint="earnings_date_gme.json")
    _, out, _ = run_card(run, "--news-limit", "2", symbol="GME")
    news = out["data"]["news"]
    assert news["days"] == 7 and news["limit"] == 2 and len(news["items"]) == 2
    assert set(news["items"][0]) == {"title", "publisher", "published", "link"}
    assert all("?" not in i["link"] and "#" not in i["link"] for i in news["items"])
    assert news["counts"]["news3d"] == 3 and news["counts"]["merged"] >= 3 and news["counts"]["returned"] == 2
    assert set(news["counts"]) == {"yahoo_rss", "nasdaq_rss", "merged", "returned", "news3d"}


# ---- earnings: the Nasdaq lookup -----------------------------------------------------------------


def test_earnings_symbol_endpoint_path(sweb, sequential, run):
    card_routes(sweb)
    _, out, _ = run_card(run)
    nasdaq = out["data"]["earnings"]["nasdaq"]
    assert (nasdaq["method"], nasdaq["date"], nasdaq["time"], nasdaq["epsEstimate"], nasdaq["numEstimates"]) == (
        "symbol_endpoint", "2026-11-18", "unknown", 2.47, 13)
    assert nasdaq["estimated"] is True and nasdaq["source"] == "nasdaq_earnings_date"
    last = out["data"]["earnings"]["lastReport"]
    assert last["date"] == "2026-08-26" and last["fiscalQuarterEnd"] == "Jul 2026" and last["eps"] == 2.22
    assert sweb.count(DAY) == 0  # the calendar is not scanned when the endpoint answers
    assert out["data"]["earnings"]["agree"] is None and "no compare" in out["data"]["earnings"]["agreeNote"]


def test_endpoint_text_variants():
    jpm = cardparts.parse_endpoint(json.loads(card_text("earnings_date_jpm.json")))
    assert (str(jpm["date"]), jpm["time"], jpm["epsEstimate"], jpm["fiscalQuarter"], jpm["estimated"]) == (
        "2026-10-13", "BMO", 5.94, "Sep 2026", False)
    gme = cardparts.parse_endpoint(json.loads(card_text("earnings_date_gme.json")))
    assert gme["date"] is None and gme["estimated"] is None and gme["time"] is None  # no date: null, never a guess
    with pytest.raises(cardparts.NotListed):
        cardparts.parse_endpoint(json.loads(card_text("earnings_date_unknown.json")))
    with pytest.raises(cardparts.nasdaq.ShapeError):
        cardparts.parse_endpoint(json.loads(card_text("earnings_date_shape.json")))
    assert cardparts.parse_surprise(json.loads(card_text("surprise_none.json"))) == []


def test_no_date_from_nasdaq_is_null_with_a_note(sweb, sequential, run):
    card_routes(sweb, "GME", endpoint="earnings_date_gme.json", surprise="surprise_none.json")
    code, out, _ = run_card(run, symbol="GME")
    earnings = out["data"]["earnings"]
    assert code == 0 and earnings["status"] == "ok"
    assert earnings["nasdaq"]["date"] is None and "null, not unknown" in earnings["nasdaq"]["note"]
    assert earnings["lastReport"]["date"] is None and "no report history" in earnings["lastReport"]["note"]
    assert sweb.count(DAY) == 0


def test_calendar_scan_stops_at_the_first_hit_and_uses_the_cache(sweb, sequential, run):
    card_routes(sweb, endpoint=None)
    sweb.add(r"analyst/NVDA/earnings-date", R(404, "gone", "text/plain"))

    def day(call):
        rows = [calendar_row("NVDA", "time-after-hours")] if call["query"]["date"] == "2026-10-14" else [calendar_row("OTHER")]
        return day_reply(rows)

    sweb.add(DAY, day)
    _, out, _ = run_card(run)
    nasdaq = out["data"]["earnings"]["nasdaq"]
    # today is Saturday 2026-10-10: the weekdays are 10-12, 10-13, 10-14; the scan stops at 10-14
    assert (nasdaq["method"], nasdaq["date"], nasdaq["time"], nasdaq["epsEstimate"]) == ("calendar_scan", "2026-10-14", "AMC", 1.5)
    assert nasdaq["daysScanned"] == 3 and sweb.count(DAY) == 3
    assert any("calendar scan was used" in w for w in out["warnings"])
    _, again, _ = run_card(run)
    assert again["data"]["earnings"]["nasdaq"]["date"] == "2026-10-14"
    assert sweb.count(DAY) == 3  # the days come from the cache
    assert again["data"]["earnings"]["nasdaq"]["cache"]["daysFetched"] == 0


def test_calendar_scan_without_a_hit_is_a_null_date_with_a_note(sweb, sequential, run):
    card_routes(sweb, endpoint=None)
    sweb.add(r"analyst/NVDA/earnings-date", R(404, "gone", "text/plain"))
    sweb.add(DAY, day_reply([]))
    code, out, _ = run_card(run)
    nasdaq = out["data"]["earnings"]["nasdaq"]
    assert code == 0 and nasdaq["status"] == "ok" and nasdaq["date"] is None and nasdaq["daysScanned"] == 50
    assert "not in the Nasdaq calendar" in nasdaq["note"] and nasdaq["scanTo"] == "2026-12-19"


def test_calendar_scan_that_cannot_read_a_day_is_partial(sweb, sequential, run):
    card_routes(sweb, endpoint=None)
    sweb.add(r"analyst/NVDA/earnings-date", R(404, "gone", "text/plain"))
    sweb.add(DAY, R(200, json.dumps({"data": "changed"})))  # the day shape changed
    code, out, _ = run_card(run)
    earnings = out["data"]["earnings"]
    assert code == 10 and out["ok"] is False and earnings["status"] == "error" and earnings["nasdaq"]["status"] == "error"
    assert "scan incomplete" in earnings["nasdaq"]["reason"]
    assert any(m["block"] == "earnings" for m in out["missing"])
    assert out["data"]["price"]["status"] == "ok" and out["data"]["news"]["status"] == "ok"  # the other blocks still come back


# ---- earnings: the E*TRADE compare ---------------------------------------------------------------


def test_etrade_agrees(sweb, sequential, etrade_world, run):
    card_routes(sweb)
    etrade_world.token()
    etrade_world.quote(quote_reply("NVDA", "11/18/2026"))
    code, out, _ = run_card(run)
    earnings = out["data"]["earnings"]
    assert code == 0 and earnings["etrade"]["status"] == "ok" and earnings["etrade"]["date"] == "2026-11-18"
    assert earnings["agree"] is True and "disagreement" not in earnings and "agreeNote" not in earnings
    assert not any("DISAGREE" in w for w in out["warnings"])
    assert out["data"]["footprint"]["requests"]["api.etrade.com"] == 1
    call = etrade_world.calls[0]
    assert call["query"]["requireEarningsDate"] == "true" and call["method"] == "GET"


def test_etrade_disagrees_both_dates_stay_and_none_is_chosen(sweb, sequential, etrade_world, run):
    card_routes(sweb)
    etrade_world.token()
    etrade_world.quote(quote_reply("NVDA", "11/19/2026"))
    code, out, _ = run_card(run)
    earnings = out["data"]["earnings"]
    assert code == 0 and earnings["agree"] is False
    assert earnings["disagreement"] == {"nasdaq": "2026-11-18", "etrade": "2026-11-19", "days": 1}
    assert earnings["nasdaq"]["date"] == "2026-11-18" and earnings["etrade"]["date"] == "2026-11-19"
    warning = [w for w in out["warnings"] if "DISAGREE" in w]
    assert len(warning) == 1 and "none is chosen" in warning[0]
    assert set(earnings) == {"source", "status", "asOf", "nasdaq", "lastReport", "etrade", "agree", "disagreement"}  # no field names a winner


@pytest.mark.parametrize("state", ["NO_TOKEN", "DEAD"])  # IDLE_RISK now renews first (v2-L1): tests/test_v2_l1_etrade.py
def test_no_live_token_skips_etrade_without_a_request(sweb, sequential, etrade_world, run, state):
    card_routes(sweb)
    if state != "NO_TOKEN":
        etrade_world.token(state)
    code, out, _ = run_card(run)
    etrade = out["data"]["earnings"]["etrade"]
    assert code == 0 and out["ok"] is True and "missing" not in out  # skipped is not partial
    assert (etrade["status"], etrade["reason"], etrade["tokenState"]) == ("skipped", "no_live_token", state)
    assert etrade_world.calls == [] and any("cross-check skipped" in w for w in out["warnings"])
    assert out["data"]["earnings"]["agree"] is None


def test_no_etrade_flag_skips_even_with_a_live_token(sweb, sequential, etrade_world, run):
    card_routes(sweb)
    etrade_world.token()
    etrade_world.quote(quote_reply("NVDA", "11/18/2026"))
    code, out, _ = run_card(run, "--no-etrade")
    assert code == 0 and out["data"]["earnings"]["etrade"] == {"status": "skipped", "source": "etrade_quotes", "reason": "not_requested"}
    assert etrade_world.calls == []


def test_etrade_error_with_a_live_token_is_partial(sweb, sequential, etrade_world, run):
    card_routes(sweb)
    etrade_world.token()
    etrade_world.quote(R(500, json.dumps({"Error": {"code": 33, "message": "boom"}})))
    code, out, _ = run_card(run)
    earnings = out["data"]["earnings"]
    assert code == 10 and out["ok"] is False and out["complete"] is False
    assert earnings["etrade"]["status"] == "error" and earnings["etrade"]["date"] is None and earnings["agree"] is None
    assert earnings["nasdaq"]["date"] == "2026-11-18" and earnings["status"] == "ok"
    assert out["missing"] == [{"block": "earnings.etrade", "source": "etrade_quotes", "reason": earnings["etrade"]["reason"]}]
    assert out["data"]["price"]["status"] == "ok"


def test_etrade_date_format_and_compare_rules():
    assert etrade_bridge.parse_date("11/05/2026").isoformat() == "2026-11-05"
    assert etrade_bridge.parse_date("2026-11-05") is None and etrade_bridge.parse_date("") is None and etrade_bridge.parse_date(None) is None
    assert cardparts.compare("2026-11-18", "2026-11-18", "ok") == (True, None, None)
    assert cardparts.compare("2026-11-18", "2026-11-14", "ok")[1] == {"nasdaq": "2026-11-18", "etrade": "2026-11-14", "days": 4}
    assert cardparts.compare(None, "2026-11-18", "ok")[0] is None
    assert cardparts.compare("2026-11-18", None, "skipped")[0] is None


# ---- sentiment and partial results ---------------------------------------------------------------


def test_reddit_is_skipped_by_default_and_sends_no_request(sweb, sequential, run):
    card_routes(sweb)
    _, out, _ = run_card(run)
    reddit = out["data"]["sentiment"]["reddit"]
    assert reddit == {"source": "reddit_rss", "status": "skipped", "reason": "not_requested", "hint": "add --reddit to read the cached feeds"}
    assert sweb.count("reddit") == 0 and out["data"]["sentiment"]["status"] == "ok"


def test_reddit_flag_never_waits(sweb, sequential, run, fake_clock):
    card_routes(sweb)
    for sub in ("wallstreetbets", "stocks", "options"):
        sweb.add(rf"reddit\.com/r/{sub}", R(200, source_text(f"reddit_{sub}.xml"), "application/rss+xml"))
    code, out, _ = run_card(run, "--reddit")
    reddit = out["data"]["sentiment"]["reddit"]
    # the first feed is fetched now; the other two must wait 65 s for the limit, so they are skipped, not waited for
    assert [reddit["subs"][s]["status"] for s in ("wallstreetbets", "stocks", "options")] == ["ok", "skipped", "skipped"]
    assert reddit["subs"]["stocks"]["reason"] == "limit_window" and reddit["status"] == "partial"
    assert sweb.count("reddit") == 1 and max(fake_clock.sleeps, default=0) < 5
    assert code == 0 and any("--reddit-wait" in w for w in out["warnings"])  # the hint is for the sentiment command


def test_one_source_failing_gives_a_partial_card_with_the_other_blocks(sweb, sequential, run):
    card_routes(sweb)
    sweb.routes = [r for r in sweb.routes if "stocktwits" not in r[0].pattern]
    sweb.add(STOCKTWITS, R(404, "gone", "text/plain"))
    code, out, _ = run_card(run)
    data = out["data"]
    assert code == 10 and out["ok"] is False and out["complete"] is False
    assert data["sentiment"]["status"] == "partial" and data["sentiment"]["stocktwits"]["status"] == "error"
    assert data["sentiment"]["apewisdom"]["status"] == "ok"
    assert [data[b]["status"] for b in ("price", "technicals", "score", "earnings", "news")] == ["ok"] * 5
    assert out["missing"][0]["block"] == "sentiment" and out["missing"][0]["source"] == "stocktwits"


def test_bars_failing_marks_price_technicals_and_score(sweb, sequential, run):
    card_routes(sweb)
    sweb.routes = [r for r in sweb.routes if "chart" not in r[0].pattern]
    sweb.add(r"/chart/NVDA\?", R(404, "gone", "text/plain"))
    code, out, _ = run_card(run)
    data = out["data"]
    assert code == 10
    assert [data[b]["status"] for b in ("price", "technicals", "score")] == ["error"] * 3
    assert data["news"]["status"] == "ok" and data["earnings"]["status"] == "ok"
    assert [m["block"] for m in out["missing"]] == ["price", "technicals"]  # the score is derived: no third entry


def test_everything_failing_is_one_error_not_a_card(sweb, sequential, run):
    sweb.add(r".", R(404, "gone", "text/plain"))
    code, out, err = run_card(run)
    assert code != 0 and out is None and err["ok"] is False


# ---- chart, footprint, threads -------------------------------------------------------------------


def test_chart_loads_matplotlib_only_with_the_flag(sweb, sequential, run, monkeypatch, tmp_path):
    import woden_data

    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.delitem(sys.modules, "woden_data.charting", raising=False)
    monkeypatch.delattr(woden_data, "charting", raising=False)
    card_routes(sweb)
    _, out, _ = run_card(run)
    assert "chart" not in out["data"] and "woden_data.charting" not in sys.modules
    code, out, _ = run_card(run, "--chart")
    chart = out["data"]["chart"]
    assert code == 0 and "woden_data.charting" in sys.modules
    assert chart["status"] == "ok" and chart["path"].endswith(".png") and (tmp_path / "var" / "charts").exists()
    assert chart["bytes"] > 1000 and (chart["width"], chart["height"]) == (1600, 900)


@pytest.mark.parametrize("partial", [False, True])
def test_chars_is_the_printed_length_without_the_footprint(sweb, sequential, capsys, partial):
    card_routes(sweb)
    if partial:
        sweb.routes = [r for r in sweb.routes if "stocktwits" not in r[0].pattern]
        sweb.add(STOCKTWITS, R(404, "gone", "text/plain"))
    code = cli.main(["card", "NVDA"])
    printed = capsys.readouterr().out
    body = json.loads(printed)
    footprint = dict(body["data"]["footprint"])
    assert code == (10 if partial else 0) and ("missing" in body) is partial
    assert footprint["chars"] == without_footprint(body)
    assert len(printed) - 1 > footprint["chars"]  # the footprint itself is not counted
    assert footprint["requestsTotal"] == sum(footprint["requests"].values()) == len(sweb.calls)
    assert footprint["cacheHits"] == 0 and footprint["cacheMisses"] > 0 and footprint["seconds"] >= 0


def test_a_warm_second_run_sends_no_request_and_counts_cache_hits(sweb, sequential, run):
    card_routes(sweb)
    _, first, _ = run_card(run)
    sent = len(sweb.calls)
    _, second, _ = run_card(run)
    assert len(sweb.calls) == sent  # fully cached
    assert second["data"]["footprint"]["requestsTotal"] == 0 and second["data"]["footprint"]["cacheHits"] >= 8
    assert second["data"]["score"]["total"] == first["data"]["score"]["total"]


def test_the_jobs_also_work_in_real_threads(sweb, run):
    card_routes(sweb)
    code, out, _ = run_card(run)
    assert code == 0 and [out["data"][b]["status"] for b in BLOCKS] == ["ok"] * 6


def test_card_takes_the_documented_flags():
    parser = argparse.ArgumentParser()
    card.add_arguments(parser)
    flags = {flag for action in parser._actions for flag in action.option_strings}
    assert {"--news-days", "--news-limit", "--reddit", "--chart", "--no-etrade"} <= flags
    assert card.NAME == "card" and card.DEFAULT_TIMEOUT == 120.0
