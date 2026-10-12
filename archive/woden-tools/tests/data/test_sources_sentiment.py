"""`sentiment`: ApeWisdom, StockTwits and Reddit as three separate blocks.

Exit rule: a skipped Reddit feed is not in `missing` (exit 0). A rate_limited or error feed is (exit 10).
"""

import json
import re
from datetime import datetime

from woden_data import cli
from woden_data.sources import reddit

from ._sources_helpers import js, reply, unavailable
from .conftest import R

APE = r"apewisdom\.io/api/v1\.0/filter/all-stocks/page/"
TWITS = r"api\.stocktwits\.com/api/2/streams/symbol/\w+\.json"
SUBS = ("wallstreetbets", "stocks", "options")


def sources_web(web, reddit_feeds=True):
    for page in (1, 2, 3):
        web.add(APE + str(page), reply(f"apewisdom_p{page}.json"))
    web.add(TWITS, reply("stocktwits_gme.json"))
    if reddit_feeds:
        for sub in SUBS:
            web.add(rf"www\.reddit\.com/r/{sub}/new/\.rss", reply(f"reddit_{sub}.xml", "application/atom+xml"))


def test_three_blocks_with_their_own_numbers(web, run):
    sources_web(web)
    code, out, err = run("sentiment", "gme", "--reddit-wait")
    assert code == 0 and err is None and out["warnings"] == []
    data = out["data"]
    assert set(data) == {"symbol", "apewisdom", "stocktwits", "reddit"}  # no blended score
    ape = data["apewisdom"]
    assert (ape["found"], ape["pagesRead"], ape["rank"], ape["mentions"], ape["mentions24hAgo"]) == (True, 2, 102, 12, 8)
    assert ape["mentionsChangePct"] == 50.0 and (ape["upvotes"], ape["rank24hAgo"]) == (30, 95)  # (12 - 8) / 8
    twits = data["stocktwits"]
    stamps = sorted(datetime.fromisoformat(m["created_at"].replace("Z", "+00:00")) for m in js("stocktwits_gme.json")["messages"])
    hours = (stamps[-1] - stamps[0]).total_seconds() / 3600
    assert twits["messages"] == 30 and twits["bullish"] + twits["bearish"] + twits["untagged"] == 30
    assert twits["messagesPerHour"] == round(30 / hours, 2)
    assert twits["newestMessageAt"] > twits["oldestMessageAt"] and twits["asOf"] == twits["newestMessageAt"]
    subs = data["reddit"]["subs"]
    assert {s: (subs[s]["posts"], subs[s]["mentions"]) for s in SUBS} == {
        "wallstreetbets": (4, 2), "stocks": (2, 0), "options": (2, 1)}
    assert subs["wallstreetbets"]["newestPostAt"] == "2026-10-10T11:00:00-04:00"
    assert all(set(b) >= {"source", "asOf", "cache"} for b in (ape, twits, data["reddit"]))
    text = json.dumps(out)
    assert "test_user" not in text and "puts on" not in text and "Daily discussion" not in text  # no user names, no post text


def test_reddit_waits_for_the_limit_only_with_the_flag(web, run):
    sources_web(web)
    code, _, _ = run("sentiment", "GME", "--reddit-wait")
    reddit_at = [c["at"] for c in web.calls if "reddit" in c["host"]]
    assert code == 0 and len(reddit_at) == 3 and reddit_at[1] - reddit_at[0] >= 65 and reddit_at[2] - reddit_at[1] >= 65


def reddit_block(out):
    return out["data"]["reddit"]


def test_default_mode_sends_one_reddit_request_and_skips_the_rest(web, run, fake_clock):
    sources_web(web)
    code, out, _ = run("sentiment", "GME")
    subs = reddit_block(out)["subs"]
    assert code == 0 and out["ok"] is True and not out.get("missing")
    assert web.count("reddit") == 1 and subs["wallstreetbets"]["status"] == "ok" and subs["wallstreetbets"]["posts"] == 4
    assert [(s, subs[s]["status"], subs[s]["reason"]) for s in ("stocks", "options")] == [
        ("stocks", "skipped", "limit_window"), ("options", "skipped", "limit_window")]
    assert 60 <= subs["stocks"]["retryInSeconds"] <= 66
    code, out, _ = run("sentiment", "GME")  # the feed is cached and the limit is closed: no new request
    assert code == 0 and web.count("reddit") == 1 and reddit_block(out)["subs"]["wallstreetbets"]["cache"]["hit"]
    fake_clock.t += 66
    code, out, _ = run("sentiment", "GME")  # the limit is open again: one more feed
    subs = reddit_block(out)["subs"]
    assert web.count("reddit") == 2 and [s for s in SUBS if subs[s]["status"] == "skipped"] == ["options"]


def test_limit_window_closed_without_cache_skips_all_three_and_exits_0(web, run, fake_clock):
    sources_web(web)
    web.calls.clear()
    run("sentiment", "GME", "--no-cache")  # one Reddit request closes the 65 s window
    assert web.count("reddit") == 1
    code, out, _ = run("sentiment", "GME", "--no-cache")
    block = reddit_block(out)
    assert code == 0 and out["ok"] is True and web.count("reddit") == 1  # no new Reddit request
    assert block["status"] == "skipped" and block["counts"] == {"ok": 0, "skipped": 3, "rateLimited": 0, "error": 0}
    assert {(f["status"], f["reason"]) for f in block["subs"].values()} == {("skipped", "limit_window")}
    assert all(f["retryInSeconds"] >= 60 for f in block["subs"].values())
    warning = next(w for w in out["warnings"] if "SKIPPED" in w)
    assert "wallstreetbets, stocks, options" in warning and "not attempted (limit_window)" in warning
    assert "--reddit-wait" in warning and not any("RATE_LIMITED" in w for w in out["warnings"])


def test_no_reddit_skips_all_three_without_a_request_or_a_cache_read(web, run):
    sources_web(web)
    run("sentiment", "GME", "--reddit-wait")  # fills the Reddit cache
    web.calls.clear()
    code, out, _ = run("sentiment", "GME", "--no-reddit")
    block = reddit_block(out)
    assert code == 0 and out["ok"] is True and web.count("reddit") == 0
    assert block["status"] == "skipped" and block["counts"]["skipped"] == 3 and block["asOf"] is None
    assert {(f["status"], f["reason"]) for f in block["subs"].values()} == {("skipped", "not_requested")}
    assert any("SKIPPED" in w and "not_requested" in w for w in out["warnings"])
    assert out["data"]["apewisdom"]["found"] is True and out["data"]["stocktwits"] is not None


def test_a_429_is_rate_limited_in_missing_and_exit_10(web, run):
    sources_web(web, reddit_feeds=False)
    web.add(r"www\.reddit\.com", R(429, "slow down", "text/plain"))
    code, out, err = run("sentiment", "GME")
    block = reddit_block(out)
    assert code == 10 and out["ok"] is False and err is None
    assert block["status"] == "rate_limited" and block["subs"]["wallstreetbets"]["status"] == "rate_limited"
    assert "429" in block["subs"]["wallstreetbets"]["reason"]
    assert [(m["sub"], m["status"]) for m in out["missing"]] == [("wallstreetbets", "rate_limited")]
    assert block["counts"] == {"ok": 0, "skipped": 2, "rateLimited": 1, "error": 0}
    assert any("RATE_LIMITED for wallstreetbets" in w and "attempted and refused" in w for w in out["warnings"])
    assert any("SKIPPED for stocks, options" in w for w in out["warnings"])


def test_a_wait_that_does_not_fit_in_the_deadline_is_rate_limited(web, run):
    sources_web(web)
    run("sentiment", "GME")  # one Reddit request closes the window
    code, out, _ = run("sentiment", "GME", "--no-cache", "--reddit-wait", "--timeout", "20")
    block = reddit_block(out)
    assert code == 10 and web.count("reddit") == 1
    assert {(f["status"], f["reason"]) for f in block["subs"].values()} == {("rate_limited", "wait_exceeds_deadline")}
    assert [m["status"] for m in out["missing"]] == ["rate_limited"] * 3
    assert any("RATE_LIMITED for wallstreetbets, stocks, options" in w for w in out["warnings"])
    assert not any("SKIPPED" in w for w in out["warnings"])


def test_mixed_one_cached_and_two_skipped_is_partial_and_exit_0(web, run, fake_clock):
    sources_web(web)
    run("sentiment", "GME")  # caches wallstreetbets only
    code, out, _ = run("sentiment", "GME")
    block = reddit_block(out)
    assert code == 0 and not out.get("missing")
    assert block["status"] == "partial" and block["counts"] == {"ok": 1, "skipped": 2, "rateLimited": 0, "error": 0}
    assert block["subs"]["wallstreetbets"]["status"] == "ok" and block["subs"]["wallstreetbets"]["cache"]["hit"]
    assert block["cache"]["hit"] is True and block["asOf"] == block["subs"]["wallstreetbets"]["asOf"]


def test_a_5xx_is_an_error_feed_in_missing_and_exit_10(web, run):
    sources_web(web, reddit_feeds=False)
    web.add(r"www\.reddit\.com", R(503, "down", "text/plain"))
    code, out, _ = run("sentiment", "GME")
    block = reddit_block(out)
    assert code == 10 and out["ok"] is False
    assert block["status"] == "error" and block["subs"]["wallstreetbets"]["status"] == "error"
    assert "503" in block["subs"]["wallstreetbets"]["reason"]
    assert [(m["sub"], m["status"]) for m in out["missing"]] == [("wallstreetbets", "error")]
    assert block["counts"] == {"ok": 0, "skipped": 2, "rateLimited": 0, "error": 1}


def test_no_reddit_with_reddit_wait_is_a_usage_error(web, run):
    code, out, err = run("sentiment", "GME", "--no-reddit", "--reddit-wait")
    assert code == 2 and out is None and err["error"] == "usage" and web.calls == []


def test_whole_word_match_and_the_stoplist(web, run):
    pattern = reddit.mention_pattern("GME", dollar_only=False)
    posts = [{"title": t, "content": ""} for t in (
        "GME", "$GME to the moon", "buy GME, now", "(GME)", "GMEX", "XGME", "gme", "$GMEX", "A$GME")]
    assert reddit.count(posts, pattern) == 4
    assert reddit.count([{"title": "IT stocks and $IT", "content": ""}, {"title": "IT only", "content": ""}],
                        reddit.mention_pattern("IT", dollar_only=True)) == 1
    sources_web(web)
    code, out, _ = run("sentiment", "IT", "--reddit-wait")
    data = out["data"]["reddit"]
    assert data["dollarOnly"] is True and any("common word" in w and "$IT" in w for w in out["warnings"])
    assert {s: data["subs"][s]["mentions"] for s in SUBS} == {"wallstreetbets": 0, "stocks": 1, "options": 0}


def test_symbol_not_in_the_pages_read_is_a_valid_result(web, run):
    sources_web(web)
    code, out, _ = run("sentiment", "NOPE", "--reddit-wait")
    ape = out["data"]["apewisdom"]
    assert code == 0 and (ape["found"], ape["pagesRead"], ape["rank"], ape["mentions"]) == (False, 3, None, None)
    assert web.count("apewisdom") == 3 and any("not in the 3 page" in w for w in out["warnings"])


def test_one_failing_sub_source_is_partial_and_the_others_stay(web, run):
    sources_web(web)
    web.routes.insert(0, (re.compile(TWITS), [unavailable()]))
    code, out, err = run("sentiment", "GME", "--reddit-wait")
    assert code == 10 and err is None and out["complete"] is False
    assert out["data"]["stocktwits"] is None and out["data"]["apewisdom"]["found"] is True
    assert [m["source"] for m in out["missing"]] == ["stocktwits"]


def test_changed_shapes_are_exit_6_and_cache_is_used(web, run):
    web.add(APE, R(200, json.dumps({"results": "gone"})))
    web.add(TWITS, R(200, json.dumps({"messages": None})))
    web.add(r"www\.reddit\.com", R(200, "<html>sign in</html>", "text/html"))
    code, out, err = run("sentiment", "GME")
    assert code == 6 and out is None and err["error"] == "source_error"
    web.routes.clear()
    sources_web(web)
    run("sentiment", "GME", "--reddit-wait")
    before = len(web.calls)
    _, out, err = run("sentiment", "GME")
    assert err is None, err
    assert len(web.calls) == before and out["data"]["apewisdom"]["cache"]["hit"] and out["data"]["stocktwits"]["cache"]["hit"]


def test_reddit_wait_raises_the_deadline_to_240_seconds():
    commands, _ = cli.discover()
    parser = cli.build_parser(commands)
    assert parser.parse_args(["sentiment", "GME"]).timeout == 60.0
    args = parser.parse_args(["sentiment", "GME", "--reddit-wait"])
    assert args.timeout == 240.0 and args.reddit_wait is True
