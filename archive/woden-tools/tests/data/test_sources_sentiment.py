"""`sentiment`: ApeWisdom, StockTwits and Reddit as three separate blocks."""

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


def test_default_mode_sends_one_reddit_request_and_reports_the_rest_as_missing(web, run, fake_clock):
    sources_web(web)
    code, out, _ = run("sentiment", "GME")
    assert code == 10 and out["ok"] is False and web.count("reddit") == 1
    assert out["data"]["reddit"]["subs"]["wallstreetbets"]["posts"] == 4
    assert [m["sub"] for m in out["missing"]] == ["stocks", "options"]
    assert 60 <= out["missing"][0]["retryInSeconds"] <= 66 and "65 s" in out["missing"][0]["reason"]
    code, out, _ = run("sentiment", "GME")  # the feed is cached and the limit is closed: no new request
    assert code == 10 and web.count("reddit") == 1 and out["data"]["reddit"]["subs"]["wallstreetbets"]["cache"]["hit"]
    fake_clock.t += 66
    code, out, _ = run("sentiment", "GME")  # the limit is open again: one more feed
    assert web.count("reddit") == 2 and [m["sub"] for m in out["missing"]] == ["options"]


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
