"""`news-scan`: Yahoo search headlines, keyword catalyst labels, mention counts, named RSS backup."""

from woden_data.commands import news_scan

from ._sources_helpers import reply, unavailable
from .conftest import R

SEARCH = r"query2\.finance\.yahoo\.com/v1/finance/search"
APE = r"apewisdom\.io/api/v1\.0/filter/all-stocks/page/1"
YAHOO_RSS = r"feeds\.finance\.yahoo\.com/rss/2\.0/headline"
NASDAQ_RSS = r"www\.nasdaq\.com/feed/rssoutbound"


def web_ok(web):
    web.add(SEARCH, reply("yahoo_search_gild.json"))
    web.add(APE, reply("apewisdom_scan.json"))


def test_headlines_have_labels_source_and_asof(web, run):
    web_ok(web)
    code, out, err = run("news-scan", "--symbols", "gild")
    assert code == 0 and err is None and out["warnings"] == []
    row = out["data"]["rows"][0]
    assert row["symbol"] == "GILD" and row["newsStatus"]["source"] == "yahoo_search" and row["newsStatus"]["found"] == 5
    titles = [n["title"] for n in row["news"]]
    assert len(titles) == 4 and not any("Old story" in t for t in titles)  # the --days 7 window is the only cut
    by = {n["title"][:12]: n for n in row["news"]}
    assert by["Gilead upgra"]["catalysts"] == ["upgrade", "fda"]
    assert by["Gilead raise"]["catalysts"] == ["guidance"]
    assert by["Acme to buy "]["catalysts"] == ["merger_acquisition", "buyback"]
    unrelated = by["Unrelated co"]
    assert unrelated["catalysts"] == ["contract"] and unrelated["mentionsSymbol"] is False  # kept, and marked
    assert all(n["source"] == "yahoo_search" and n["asOf"] and n["published"] for n in row["news"])
    assert [n["published"] for n in row["news"]] == sorted((n["published"] for n in row["news"]), reverse=True)
    m = row["mentions"]
    assert (m["rank"], m["mentions"], m["mentions24hAgo"], m["mentionsRatio"], m["spike3x"]) == (1, 300, 90, 3.33, True)
    assert out["data"]["counts"] == {"symbols": 1, "headlines": 4, "withCatalyst": 4, "mentionSpike3x": 1}
    assert any(c["host"] == "query2.finance.yahoo.com" and c["query"]["q"] == "GILD" for c in web.calls)


def test_mentions_flags_and_symbols_off_the_list(web, run):
    web_ok(web)
    _, out, _ = run("news-scan", "--symbols", "GME,AMD,ZZZZ")
    rows = {r["symbol"]: r["mentions"] for r in out["data"]["rows"]}
    assert rows["GME"]["mentionsRatio"] == 1.5 and rows["GME"]["spike3x"] is False
    assert rows["AMD"]["mentionsRatio"] is None and rows["AMD"]["spike3x"] is False  # 0 mentions 24 h ago: no ratio
    assert rows["ZZZZ"] == {"onList": False, "source": "apewisdom", "asOf": rows["ZZZZ"]["asOf"]}


def test_market_top_adds_the_most_mentioned_symbols(web, run):
    web_ok(web)
    _, out, _ = run("news-scan", "--market-top", "2", "--no-mentions")
    assert [r["symbol"] for r in out["data"]["rows"]] == ["GILD", "GME"]  # rank 1 and 2
    assert out["data"]["filters"]["marketTop"] == 2 and "mentions" in out["data"]["rows"][0]


def test_search_failure_uses_the_named_rss_backup(web, run):
    web.add(SEARCH, unavailable())
    web.add(YAHOO_RSS, reply("yahoo_gme.xml"))
    web.add(NASDAQ_RSS, reply("nasdaq_gme.xml"))
    code, out, _ = run("news-scan", "--symbols", "GME", "--days", "30", "--no-mentions")
    row = out["data"]["rows"][0]
    assert code == 0 and row["newsStatus"]["source"] == "yahoo_rss"
    assert row["newsStatus"]["fallbackFrom"]["source"] == "yahoo_search"
    assert out["warnings"][0].startswith("GME: PRIMARY FAILED") and "backup source yahoo_rss" in out["warnings"][0]
    assert row["news"] and all(n["source"] == "yahoo_rss" for n in row["news"])


def test_a_symbol_with_no_working_source_is_partial(web, run):
    web.add(SEARCH, unavailable())
    web.add(YAHOO_RSS, unavailable())
    web.add(NASDAQ_RSS, unavailable())
    code, out, _ = run("news-scan", "--symbols", "GME", "--no-mentions")
    assert code == 10 and out["complete"] is False and out["missing"][0]["symbol"] == "GME"
    assert out["data"]["rows"][0]["news"] == []


def test_usage_errors(run):
    assert run("news-scan")[0] == 2
    assert run("news-scan", "--symbols", "bad symbol")[0] == 2
    assert run("news-scan", "--symbols-file", "no-such-file.txt")[0] == 2


def test_tag_rules_are_labels_on_the_headline_text():
    assert news_scan.tag("Analyst downgrades ACME on weak outlook") == ["downgrade", "guidance"]
    assert news_scan.tag("FDA approval for new drug") == ["fda"]
    assert news_scan.tag("Company announces $2B repurchase program") == ["buyback"]
    assert news_scan.tag("Quiet day on the tape") == []
