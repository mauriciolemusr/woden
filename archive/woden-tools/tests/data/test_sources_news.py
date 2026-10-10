"""`news`: two RSS feeds, dates, HTML strip, dedupe, partial results, safe XML."""

import pytest

from woden_data.errors import SourceError
from woden_data.sources import rss
from woden_data.sources._util import strip_html

from ._sources_helpers import reply, unavailable
from .conftest import R

YAHOO = r"feeds\.finance\.yahoo\.com/rss/2\.0/headline"
NASDAQ = r"www\.nasdaq\.com/feed/rssoutbound"
DUP_TITLE = "GameStop Just Ripped 35% in a Month: Are Ryan Cohen’s Insider Purchases Your Buy Signal?"


def feeds(web):
    web.add(YAHOO, reply("yahoo_gme.xml"))
    web.add(NASDAQ, reply("nasdaq_gme.xml"))


def test_merge_dedupe_sort_and_shape(web, run):
    feeds(web)
    code, out, err = run("news", "gme", "--days", "14")
    assert code == 0 and err is None and out["warnings"] == []
    data = out["data"]
    assert data["counts"] == {"yahoo_rss": 4, "nasdaq_rss": 3, "duplicatesRemoved": 1, "returned": 6}
    assert set(data["asOf"]) == {"yahoo_rss", "nasdaq_rss"}
    items = data["items"]
    assert [i["published"] for i in items] == sorted((i["published"] for i in items), reverse=True)  # newest first
    dup = next(i for i in items if i["title"] == DUP_TITLE)
    assert dup["source"] == "yahoo_rss" and dup["sources"] == ["yahoo_rss", "nasdaq_rss"]  # the oldest copy is kept
    assert dup["published"] == "2026-10-05T11:48:05-04:00" and dup["link"].startswith("https://247wallst.com/")
    nasdaq_only = next(i for i in items if i["source"] == "nasdaq_rss")
    assert nasdaq_only["sources"] == ["nasdaq_rss"] and nasdaq_only["publisher"] == "NASDAQ.com"
    assert web.calls[0]["query"] == {"s": "GME", "region": "US", "lang": "en-US"}
    assert web.calls[1]["query"] == {"symbol": "GME"}


def test_default_window_is_7_days_and_limit_cuts_the_list(web, run):
    feeds(web)
    _, out, _ = run("news", "GME")  # now = 2026-10-10; the Nasdaq items of Oct 1 and 2 are older than 7 days
    assert out["data"]["counts"]["returned"] == 4 and out["data"]["counts"]["nasdaq_rss"] == 1
    _, out, _ = run("news", "GME", "--limit", "2")
    assert [i["published"][:10] for i in out["data"]["items"]] == ["2026-10-08", "2026-10-08"]


def test_one_feed_failing_is_partial(web, run):
    web.add(YAHOO, reply("yahoo_gme.xml"))
    web.add(NASDAQ, unavailable())
    code, out, err = run("news", "GME")
    assert code == 10 and err is None and out["ok"] is False and out["complete"] is False
    assert out["missing"] == [{"source": "nasdaq_rss", "reason": "www.nasdaq.com not available (HTTP 503)"}]
    assert out["data"]["counts"]["yahoo_rss"] == 4 and out["data"]["asOf"]["nasdaq_rss"] is None


def test_unsafe_or_changed_feeds_are_refused_with_exit_6(web, run):
    bodies = [
        '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>',
        '<rss><channel><!ENTITY b "x"><item><title>t</title></item></channel></rss>',
        "<html><body>Please sign in</body></html>",
        '{"error": "changed"}',
        "<root><item><title>t</title></item></root>",
    ]
    for body in bodies:
        web.routes.clear()
        web.add(r"feeds\.finance|nasdaq\.com/feed", R(200, body, "application/rss+xml"))
        code, out, err = run("news", "GME", "--no-cache")
        assert code == 6 and out is None and err["error"] == "source_error", body
        assert "aaaa" not in err["reason"]


def test_doctype_is_named_in_the_reason():
    with pytest.raises(SourceError, match="DOCTYPE"):
        rss.parse_items('<!DOCTYPE a [<!ENTITY x "y">]><rss/>', "test feed")


def test_rss_dates_html_and_atom():
    assert rss.parse_date("Thu, 08 Oct 2026 23:37:00 +0000").isoformat() == "2026-10-08T23:37:00+00:00"
    assert rss.parse_date("Thu, 08 Oct 2026 19:37:00 -0400").isoformat() == "2026-10-08T23:37:00+00:00"
    assert rss.parse_date("2026-10-08T23:37:00+02:00").isoformat() == "2026-10-08T21:37:00+00:00"
    assert rss.parse_date("not a date") is None and rss.parse_date("") is None
    assert strip_html("<b>Fed</b> cuts &amp; markets <i>rally</i>  today") == "Fed cuts & markets rally today"
    assert strip_html("5 < 6 and 7 > 3") == "5 < 6 and 7 > 3"
    atom = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry><author><name>someone</name></author><title>T</title>'
        '<link href="https://example.com/a"/><published>2026-10-08T23:37:00+00:00</published></entry></feed>'
    )
    item = rss.parse_items(atom, "atom")[0]
    assert (item["title"], item["link"], item["publisher"]) == ("T", "https://example.com/a", None)  # author never read


def test_dedupe_keys_link_and_title():
    assert rss.link_key("HTTPS://WWW.Example.com/Story/One/?utm=1#top") == "www.example.com/Story/One"
    assert rss.link_key("http://www.example.com/Story/One") == "www.example.com/Story/One"
    assert rss.title_key("Stock’s UP, again!") == rss.title_key("stock s up again")
    from datetime import datetime, timezone

    def item(source, link, title, hour):
        return {"source": source, "link": link, "title": title, "publisher": None,
                "published": datetime(2026, 10, 8, hour, tzinfo=timezone.utc)}

    merged, removed = rss.merge([
        item("nasdaq_rss", "https://a.com/x?ref=n", "One", 9),
        item("yahoo_rss", "https://A.com/x#frag", "Different title", 8),  # same link, older
        item("yahoo_rss", "https://b.com/y", "one", 10),  # same title as the first
    ])
    assert removed == 2 and len(merged) == 1
    assert merged[0]["source"] == "yahoo_rss" and merged[0]["sources"] == ["yahoo_rss", "nasdaq_rss"]


def test_feeds_are_cached_for_10_minutes(web, run, fake_clock):
    feeds(web)
    run("news", "GME")
    _, out, _ = run("news", "GME")
    assert len(web.calls) == 2 and out["data"]["cache"]["yahoo_rss"]["hit"] is True
    fake_clock.t = 601
    run("news", "GME")
    assert len(web.calls) == 4


def test_bad_arguments_are_usage_errors(web, run):
    for argv in (("GME", "--days", "0"), ("GME", "--limit", "x"), ("GME", "--limit", "999"), ("BAD SYM",)):
        code, out, err = run("news", *argv)
        assert code == 2 and out is None and err["error"] == "usage"
    assert web.calls == []
