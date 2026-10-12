"""`screen`: inputs, one ApeWisdom pass, found:false, the mention baseline store, deadline, bad symbols, no Reddit."""

import json
import threading

from woden_data import cache as cache_module
from woden_data import mentions
from woden_data.commands import screen

from ._scanner_helpers import (  # noqa: F401
    APE, NASDAQ_RSS, STOCKTWITS, YAHOO_RSS, one_after_another, screen_routes, sweb, write_json, write_list,
)
from ._sources_helpers import unavailable
from .conftest import R


def rows_by_symbol(out):
    return {r["symbol"]: r for r in out["data"]["rows"]}


def test_screen_plain_list_every_input_and_one_apewisdom_pass(sweb, run, tmp_path):
    screen_routes(sweb)
    code, out, err = run("screen", "--from-list", write_list(tmp_path, ["# watch", "gme  # first token only", "", "NVDA"]))
    assert code == 0 and err is None and out["ok"] is True
    data = out["data"]
    assert data["scoreVersion"] == "v1" and data["count"] == data["ranked"] == 2 and data["top"] == 15
    assert [r["symbol"] for r in data["rows"]] == ["GME", "NVDA"] and [r["rank"] for r in data["rows"]] == [1, 2]
    gme, nvda = data["rows"]
    assert gme["inputs"] == {"breakout": True, "rsi14": 72.5, "volumeRatio": 1.58, "mentions": 80,
                             "mentionsBaseline": None, "news3d": 3}
    assert (gme["total"], gme["maxAvailable"], gme["scoredComponents"]) == (5, 5, 4)
    assert {c["name"]: c["status"] for c in gme["components"]}["mentions"] == "not_available"  # no baseline yet
    assert (nvda["total"], nvda["maxAvailable"]) == (1, 5)
    for block, keys in (
        ("technicals", {"source", "asOf", "close", "rsi14", "volumeRatio", "breakout", "sma20", "sma50", "sma200",
                        "atrPct", "trendLabel", "basisDate", "cache"}),
        ("stocktwits", {"source", "asOf", "bullish", "bearish", "messagesPerHour", "scored"}),
        ("mentions", {"source", "asOf", "found", "mentions", "mentions24hAgo", "rank", "baseline"}),
        ("news", {"asOf", "news3d", "counts", "duplicatesRemoved"}),
    ):
        assert keys <= set(gme[block]), block
    assert gme["technicals"]["source"] == "yahoo_chart" and gme["technicals"]["basisDate"] == "2026-10-09"
    assert gme["stocktwits"]["scored"] is False and gme["stocktwits"]["bullish"] > 0
    assert gme["news"]["counts"] == {"yahoo_rss": 3, "nasdaq_rss": 0} and gme["news"]["news3d"] == 3
    # ApeWisdom: both pages once for two symbols, never one call per symbol
    assert sweb.count(APE) == 2 and sweb.count(STOCKTWITS) == 2
    assert data["requests"] == {"apewisdom.io": 2, "api.stocktwits.com": 2, "feeds.finance.yahoo.com": 2,
                                "query1.finance.yahoo.com": 2, "www.nasdaq.com": 2}
    assert data["requestsTotal"] == 10 and data["cacheHits"] == 0
    assert "www.reddit.com" not in {c["host"] for c in sweb.calls}  # no Reddit in screen
    assert data["apewisdom"]["pagesRead"] == 2 and data["apewisdom"]["tickers"] == 5  # the dup GME is read once


def test_found_false_is_data_not_unknown(sweb, run, tmp_path):
    screen_routes(sweb)
    _, out, _ = run("screen", "--from-list", write_list(tmp_path, ["GME", "NVDA"]))
    rows = rows_by_symbol(out)
    nvda = rows["NVDA"]["mentions"]
    assert nvda["found"] is False and nvda["mentions"] is None and nvda["rank"] is None
    assert "not mentioned on its list" in nvda["note"] and nvda["cache"]["pagesRead"] == 2
    assert not any("ApeWisdom" in w for w in rows["NVDA"]["warnings"])  # found:false is not a warning
    assert rows["GME"]["mentions"]["found"] is True and rows["GME"]["mentions"]["rank"] == 1


def test_earnings_window_json_input_keeps_date_and_time(sweb, run, tmp_path):
    screen_routes(sweb)
    window = {"ok": True, "command": "earnings-window", "data": {"rows": [
        {"symbol": "NVDA", "date": "2026-10-14", "time": "AMC"}, {"symbol": "GME", "date": "2026-10-13", "time": "BMO"}]}}
    code, out, _ = run("screen", "--from-list", write_json(tmp_path, window))
    assert code == 0 and out["data"]["input"]["kind"] == "earnings-window"
    rows = rows_by_symbol(out)
    assert rows["GME"]["earnings"] == {"date": "2026-10-13", "time": "BMO"}
    assert rows["NVDA"]["earnings"] == {"date": "2026-10-14", "time": "AMC"}
    _, out, _ = run("screen", "--from-list", write_json(tmp_path, dict(window, ok=False), "p.json"))
    assert any("partial" in w for w in out["warnings"])
    code, _, err = run("screen", "--from-list", write_json(tmp_path, {"data": {}}, "bad.json"))
    assert code == 2 and err["error"] == "usage"


def test_baseline_needs_20_stored_days_and_uses_the_30_days_before_today(sweb, run, tmp_path):
    screen_routes(sweb)
    path = write_list(tmp_path, ["GME"])
    with cache_module.Cache() as cache:
        for day in range(11, 30):  # 19 days (Sep 11 to Sep 29): not enough
            cache.record_mentions(f"2026-09-{day:02d}", {"GME": 10})
    _, out, _ = run("screen", "--from-list", path, "--no-cache")
    gme = out["data"]["rows"][0]
    assert gme["mentions"]["baseline"] is None and gme["mentions"]["baselineDays"] == 19
    assert "mention baseline: 19 of 20 days stored; not scored" in gme["warnings"]
    with cache_module.Cache() as cache:  # a 20th day, and a day 31 days before today (outside the window)
        cache.record_mentions("2026-09-10", {"GME": 10})
        cache.record_mentions("2026-09-09", {"GME": 99999})
    _, out, _ = run("screen", "--from-list", path, "--no-cache")
    gme = out["data"]["rows"][0]
    assert gme["mentions"]["baselineDays"] == 20 and gme["mentions"]["baseline"] == 10.0  # the mean of the 20 days
    assert gme["inputs"]["mentionsBaseline"] == 10.0 and gme["inputs"]["mentions"] == 80
    mention = next(c for c in gme["components"] if c["name"] == "mentions")
    assert (mention["status"], mention["points"]) == ("scored", 1) and gme["total"] == 6 and gme["maxAvailable"] == 6
    assert not any("baseline" in w for w in gme["warnings"])


def test_baseline_store_keeps_the_max_of_the_day_and_every_run_writes(sweb, run, tmp_path):
    screen_routes(sweb)
    run("screen", "--from-list", write_list(tmp_path, ["GME"]))
    with cache_module.Cache() as cache:
        stored = dict(cache.conn.execute("SELECT symbol, mentions FROM mention_daily WHERE date = '2026-10-10'").fetchall())
        assert stored == {"GME": 80, "TSLA": 50, "JPM": 9, "AMD": 7, "SOFI": 4}  # every ticker on the pages, today's date
        cache.record_mentions("2026-10-10", {"GME": 60, "TSLA": 500})
        today = cache.mention_stats("2026-10-10", "2026-10-10")
        assert today["GME"] == (1, 80.0) and today["TSLA"] == (1, 500.0)  # the lower count did not replace the larger
    assert mentions.baseline_for({"X": (20, 7.5)}, "X") == (7.5, 20, None)
    assert mentions.baseline_for({"X": (19, 7.5)}, "X")[0] is None and mentions.baseline_for({}, "Y")[1] == 0


def test_apewisdom_cache_and_a_later_page_failure_is_unknown_not_found_false(sweb, run, tmp_path):
    screen_routes(sweb)
    path = write_list(tmp_path, ["GME", "NVDA"])
    run("screen", "--from-list", path)
    calls = len(sweb.calls)
    _, out, _ = run("screen", "--from-list", path)
    assert len(sweb.calls) == calls and out["data"]["cacheHits"] == 10 and out["data"]["requestsTotal"] == 0
    sweb.routes[:] = [r for r in sweb.routes if "page/2" not in r[0].pattern]
    sweb.add(APE + "2", unavailable())  # page 2 fails on a fresh run
    code, out, _ = run("screen", "--from-list", path, "--no-cache")
    assert code == 10 and any(m["source"] == "apewisdom" and "page 2" in m["reason"] for m in out["missing"])
    nvda = rows_by_symbol(out)["NVDA"]["mentions"]
    assert nvda["found"] is None and "unknown" in nvda["note"] and out["data"]["apewisdom"]["complete"] is False


def test_deadline_near_stops_new_symbols_and_prints_what_finished(sweb, run, tmp_path, one_after_another, monkeypatch):
    screen_routes(sweb)
    calls = []

    def near(ctx):
        calls.append(1)
        return len(calls) > 1  # the first symbol starts, then the deadline is near

    monkeypatch.setattr(screen, "_near_deadline", near)
    code, out, _ = run("screen", "--from-list", write_list(tmp_path, ["GME", "NVDA"]))
    assert code == 10 and out["complete"] is False
    rows = rows_by_symbol(out)
    assert rows["GME"]["rank"] == 1 and rows["GME"]["technicals"]["close"] is not None  # finished: printed
    assert rows["NVDA"]["rank"] is None and rows["NVDA"]["error"] == "not run: deadline near"  # listed, with the reason
    assert list(rows)[-1] == "NVDA" and out["data"]["count"] == 2 and out["data"]["ranked"] == 1
    reasons = {(m.get("symbol"), m["source"]): m["reason"] for m in out["missing"]}
    assert reasons[("NVDA", "yahoo_chart")] == "not run: deadline near"
    assert reasons[("GME", "stocktwits")] == "not run: deadline near"
    assert sweb.count("chart/NVDA") == 0 and sweb.count(STOCKTWITS) == 0


def test_bad_symbols_go_to_missing_and_are_listed_last(sweb, run, tmp_path):
    screen_routes(sweb)
    sweb.add(r"/chart/ZZZZ\?", R(404, json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}})))
    code, out, _ = run("screen", "--from-list", write_list(tmp_path, ["ZZZZ", "GME", "BAD$$", "NVDA", "gme"]))
    assert code == 10 and out["ok"] is False
    assert [r["symbol"] for r in out["data"]["rows"]] == ["GME", "NVDA", "ZZZZ", "BAD$$"]  # GME is listed once
    assert out["data"]["ranked"] == 2
    rows = rows_by_symbol(out)
    assert rows["ZZZZ"]["rank"] is None and rows["ZZZZ"]["error"] == "unknown symbol ZZZZ"
    assert rows["BAD$$"]["rank"] is None and "symbol must be" in rows["BAD$$"]["error"]
    missing = {(m["symbol"], m["source"]) for m in out["missing"]}
    assert ("ZZZZ", "yahoo_chart") in missing and ("BAD$$", "input") in missing
    code, _, err = run("screen", "--from-list", write_list(tmp_path, ["ZZZZ"], "only.txt"))
    assert code == 2 and err["error"] == "usage"  # no symbol has bars: the command fails, like `scan`


def test_a_failed_source_is_null_plus_missing_never_zero(sweb, run, tmp_path):
    screen_routes(sweb)
    sweb.routes[:] = [r for r in sweb.routes if "stocktwits" not in r[0].pattern and "nasdaq" not in r[0].pattern]
    sweb.add(STOCKTWITS, unavailable())
    sweb.add(NASDAQ_RSS, unavailable())
    code, out, _ = run("screen", "--from-list", write_list(tmp_path, ["GME", "NVDA"]))
    assert code == 10
    gme = rows_by_symbol(out)["GME"]
    assert gme["stocktwits"] is None and gme["news"]["counts"]["nasdaq_rss"] is None and gme["news"]["complete"] is False
    assert gme["news"]["news3d"] == 3 and gme["inputs"]["news3d"] == 3  # the Yahoo count already meets the rule: scored
    assert {c["name"]: c["status"] for c in gme["components"]}["news"] == "scored"
    sources = {(m["symbol"], m["source"]) for m in out["missing"]}
    assert {("GME", "stocktwits"), ("NVDA", "nasdaq_rss"), ("NVDA", "stocktwits")} <= sources
    assert any("floor" in w for w in gme["warnings"])


def test_a_news_floor_below_the_rule_is_not_available_not_a_no(sweb, run, tmp_path):
    screen_routes(sweb)
    sweb.routes[:] = [r for r in sweb.routes if "finance" not in r[0].pattern]
    sweb.add(YAHOO_RSS, unavailable())  # only the Nasdaq feed answers: 0 items in 3 days
    code, out, _ = run("screen", "--from-list", write_list(tmp_path, ["GME"]))
    gme = out["data"]["rows"][0]
    assert code == 10 and gme["news"]["news3d"] == 0 and gme["news"]["complete"] is False
    assert gme["inputs"]["news3d"] == 0  # shown as the count it is
    assert {c["name"]: c["status"] for c in gme["components"]}["news"] == "not_available"  # but not scored as a no


def test_top_is_only_a_marker_and_no_thread_is_left(sweb, run, tmp_path):
    screen_routes(sweb)
    before = {t.name for t in threading.enumerate()}
    _, out, _ = run("screen", "--from-list", write_list(tmp_path, ["NVDA", "GME"]), "--top", "1")
    data = out["data"]
    assert data["top"] == 1 and [(r["symbol"], r["inTop"]) for r in data["rows"]] == [("GME", True), ("NVDA", False)]
    assert data["count"] == 2  # rows below the top N are still printed
    assert {t.name for t in threading.enumerate()} == before


def test_symbols_are_dealt_to_the_workers_in_turn():
    assert screen._split(["A", "B", "C", "D", "E"], 2) == [["A", "C", "E"], ["B", "D"]]
    assert screen._split(["A"], 2) == [["A"]]
