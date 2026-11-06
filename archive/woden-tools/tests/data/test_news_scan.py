"""`news-scan`: Yahoo RSS primary, Yahoo search backup, SEC filings rows, catalyst labels, mention counts.

The older tests below read the Yahoo search path with `--force-fallback --no-filings` (the backup is now the search).
"""

from woden_data.commands import news_scan

from ._sources_helpers import reply, sec_contact, unavailable  # noqa: F401  (a fixture is imported)
from .conftest import R

SEARCH = r"query2\.finance\.yahoo\.com/v1/finance/search"
APE = r"apewisdom\.io/api/v1\.0/filter/all-stocks/page/1"
YAHOO_RSS = r"feeds\.finance\.yahoo\.com/rss/2\.0/headline"
NASDAQ_RSS = r"www\.nasdaq\.com/feed/rssoutbound"


OLD = ("--force-fallback", "--no-filings")  # read the Yahoo search backup without the SEC filings rows
SEC_TICKERS = r"www\.sec\.gov/files/company_tickers\.json"
SEC_SUBMISSIONS = r"data\.sec\.gov/submissions/CIK0001000001"


def web_ok(web):
    web.add(SEARCH, reply("yahoo_search_gild.json"))
    web.add(APE, reply("apewisdom_scan.json"))


def test_headlines_have_labels_source_and_asof(web, run):
    web_ok(web)
    code, out, err = run("news-scan", "--symbols", "gild", *OLD)
    assert code == 0 and err is None and len(out["warnings"]) == 1 and "--force-fallback" in out["warnings"][0]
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
    _, out, _ = run("news-scan", "--symbols", "GME,AMD,ZZZZ", *OLD)
    rows = {r["symbol"]: r["mentions"] for r in out["data"]["rows"]}
    assert rows["GME"]["mentionsRatio"] == 1.5 and rows["GME"]["spike3x"] is False
    assert rows["AMD"]["mentionsRatio"] is None and rows["AMD"]["spike3x"] is False  # 0 mentions 24 h ago: no ratio
    assert rows["ZZZZ"] == {"onList": False, "source": "apewisdom", "asOf": rows["ZZZZ"]["asOf"]}


def test_market_top_adds_the_most_mentioned_symbols(web, run):
    web_ok(web)
    _, out, _ = run("news-scan", "--market-top", "2", "--no-mentions", "--force-fallback")
    assert [r["symbol"] for r in out["data"]["rows"]] == ["GILD", "GME"]  # rank 1 and 2
    assert out["data"]["filters"]["marketTop"] == 2 and "mentions" in out["data"]["rows"][0]


def test_yahoo_rss_is_primary_and_the_company_filing_is_a_row(web, run, sec_contact):
    """The AZN 11/04 case: the company 8-K (or 6-K) appears next to the Yahoo RSS headlines."""
    web.add(YAHOO_RSS, reply("yahoo_acme.xml"))
    web.add(SEC_TICKERS, reply("company_tickers_acme.json"))
    web.add(SEC_SUBMISSIONS, reply("sec_subm_acme.json"))
    web.add(r"news\.google\.com/rss/search", reply("google_news_acme.xml"))
    code, out, err = run("news-scan", "--symbol", "ACME", "--days", "7", "--no-mentions")
    row = out["data"]["rows"][0]
    assert code == 0 and err is None and out["warnings"] == [] and row["newsStatus"]["fallbackFrom"] is None
    assert row["newsStatus"]["source"] == "yahoo_rss" and row["newsStatus"]["filings"] == 3
    by_kind = {}
    for n in row["news"]:
        by_kind.setdefault(n.get("kind", "news"), []).append(n)
    filings = by_kind["filing"]
    # 8-K 2.02, S-1, 8-K 5.02 are rows; the 9.01-only 8-K, the 13G and the 10-Q are not
    assert [f["form"] for f in filings] == ["8-K", "S-1", "8-K"] and filings[0]["items"] == ["2.02", "7.01", "9.01"]
    assert all(f["source"] == "sec_submissions" and f["link"].startswith("https://www.sec.gov/Archives/") for f in filings)
    assert row["news"][0]["published"] >= row["news"][-1]["published"] and len(by_kind["news"]) == 2
    # Google News name search: only items that name the company and that no other row has (the "raises outlook" copy is a duplicate)
    assert [n["title"] for n in by_kind["name_search"]] == ["Acme announces new plant in Texas"]
    assert row["newsStatus"]["nameSearch"] == {"company": "Acme", "added": 1}
    assert any(c["host"] == "feeds.finance.yahoo.com" and c["query"]["s"] == "ACME" for c in web.calls)
    assert not any("yahoo_search" in n["source"] for n in row["news"]) and web.count("v1/finance/search") == 0


def test_rss_failure_goes_to_the_search_then_nasdaq(web, run):
    web.add(YAHOO_RSS, unavailable())
    web.add(SEARCH, unavailable())
    web.add(NASDAQ_RSS, reply("nasdaq_gme.xml"))
    code, out, _ = run("news-scan", "--symbols", "GME", "--days", "30", "--no-mentions", "--no-filings")
    row = out["data"]["rows"][0]
    assert code == 0 and row["newsStatus"]["source"] == "nasdaq_rss"
    assert row["newsStatus"]["fallbackFrom"]["source"] == "yahoo_rss"
    assert out["warnings"][0].startswith("GME: PRIMARY FAILED") and "backup source nasdaq_rss" in out["warnings"][0]
    assert row["news"] and all(n["source"] == "nasdaq_rss" for n in row["news"])


def test_a_symbol_with_no_working_source_is_partial(web, run):
    web.add(SEARCH, unavailable())
    web.add(YAHOO_RSS, unavailable())
    web.add(NASDAQ_RSS, unavailable())
    code, out, _ = run("news-scan", "--symbols", "GME", "--no-mentions", "--no-filings")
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
