"""`insiders`: SEC Form 4 rows with every code, filters as flags, cache, store, named backups."""

import sqlite3

import pytest

from woden_data import http
from woden_data.sources import finviz_insiders, form4, openinsider

from ._sources_helpers import reply, sec_contact, text, unavailable  # noqa: F401  (sec_contact is a fixture)
from .conftest import R

TICKERS = r"www\.sec\.gov/files/company_tickers\.json"
INDEX_FRI = r"daily-index/2026/QTR4/form\.20261009\.idx"
FEED = r"cgi-bin/browse-edgar"
BUY = r"edgar/data/1000001/0001000001-26-000010\.txt"
GRANT = r"edgar/data/1000001/0001000001-26-000011\.txt"
FUND = r"edgar/data/3000009/0003000009-26-000012\.txt"
FEED_FILING = r"0001000001-26-000020\.txt"
OPENINSIDER = r"openinsider\.com/screener"
FINVIZ = r"finviz\.com/insidertrading\.ashx"


def sec_routes(web):
    web.add(TICKERS, reply("company_tickers_acme.json"))
    web.add(INDEX_FRI, R(200, text("form4_index_20261102.idx"), "text/plain"))
    web.add(BUY, R(200, text("form4_filing_buy.txt"), "text/plain"))
    web.add(GRANT, R(200, text("form4_filing_grant.txt"), "text/plain"))


def test_rows_keep_every_code_with_source_and_asof(web, run, sec_contact):
    sec_routes(web)
    code, out, err = run("insiders", "--days", "2")  # now = Sat 2026-10-10 -> only Friday has an index
    assert code == 0 and err is None and out["warnings"] == []
    data = out["data"]
    assert data["source"] == "sec_form4" and data["fallback"] is None
    assert data["counts"] == {"rowsBeforeFilters": 5, "rows": 5, "byCode": {"A": 1, "G": 1, "M": 1, "P": 2}}
    cov = data["coverage"]
    assert cov["indexDays"] == ["2026-10-09"] and cov["filingsListed"] == 3 and cov["filingsParsed"] == 2
    assert cov["filingsSkippedNotInScope"] == 1 and cov["currentFeedUsed"] is False  # the fund has no ticker
    rows = data["rows"]
    assert [r["accession"] for r in rows][:2] == ["0001000001-26-000011"] * 2  # newest filing first
    p = next(r for r in rows if r["code"] == "P" and r["shares"] == 2000)
    assert (p["symbol"], p["insider"], p["title"], p["price"], p["value"], p["ownedAfter"]) == (
        "ACME", "DOE JANE", "CEO", 25.5, 51000.0, 12000)
    assert p["roles"] == ["Officer", "Director"] and p["acquiredDisposed"] == "A" and p["ownership"] == "D"
    assert p["source"] == "sec_form4" and p["asOf"] == p["filedAt"] == "2026-11-02T15:30:45-05:00"
    assert p["url"].endswith("/000100000126000010/0001000001-26-000010-index.htm")
    deriv = next(r for r in rows if r["table"] == "derivative")
    assert deriv["code"] == "M" and deriv["line"] == 1000
    no_price = next(r for r in rows if r["code"] == "A")
    assert no_price["price"] is None and no_price["value"] is None
    assert data["asOf"] == {"sec_form4": "2026-11-02T16:15:00-05:00"}


def test_sec_requests_use_the_sec_user_agent_and_pacing(web, run, sec_contact):
    sec_routes(web)
    run("insiders", "--days", "2")
    assert all(c["headers"]["User-Agent"].endswith("(tester@woden.local)") for c in web.calls)
    assert {c["host"] for c in web.calls} == {"www.sec.gov"}


def test_filters_are_flags_and_drop_only_what_they_name(web, run, sec_contact):
    sec_routes(web)
    _, out, _ = run("insiders", "--days", "2", "--code", "P", "--min-value", "50000")
    data = out["data"]
    assert data["counts"]["rows"] == 1 and data["counts"]["rowsBeforeFilters"] == 5
    assert data["filters"] == {"code": ["P"], "minValue": 50000.0, "symbol": None}
    _, out, _ = run("insiders", "--days", "2", "--code", "P,G")
    assert out["data"]["counts"]["byCode"] == {"G": 1, "P": 2}


def test_symbol_narrows_the_fetch(web, run, sec_contact):
    sec_routes(web)
    _, out, _ = run("insiders", "--days", "2", "--symbol", "othr")
    assert out["data"]["rows"] == [] and out["data"]["coverage"]["filingsToParse"] == 0
    assert web.count(r"/0001000001-26-0000") == 0  # no filing was fetched
    _, out, _ = run("insiders", "--days", "2", "--symbol", "ACME")
    assert out["data"]["counts"]["rows"] == 5 and out["data"]["coverage"]["filingsToParse"] == 2
    _, out, _ = run("insiders", "--days", "2", "--symbol", "NOPE")
    assert any("NOPE is not in the SEC ticker file" in w for w in out["warnings"])


def test_include_unlisted_parses_every_filing(web, run, sec_contact):
    sec_routes(web)
    web.add(FUND, R(200, "<SEC-DOCUMENT>no xml here</SEC-DOCUMENT>", "text/plain"))
    _, out, _ = run("insiders", "--days", "2", "--include-unlisted")
    assert out["data"]["coverage"]["filingsParsed"] == 3 and out["data"]["coverage"]["filingsSkippedNotInScope"] == 0


def test_parsed_filings_are_cached_by_accession(web, run, sec_contact):
    sec_routes(web)
    run("insiders", "--days", "2")
    before = web.count(r"0001000001-26-0000\d\d\.txt")
    _, out, _ = run("insiders", "--days", "2")
    assert web.count(r"0001000001-26-0000\d\d\.txt") == before  # no new filing fetch
    assert out["data"]["coverage"]["filingsFromCache"] == 2 and out["data"]["counts"]["rows"] == 5
    run("insiders", "--days", "2", "--no-cache")
    assert web.count(r"0001000001-26-0000\d\d\.txt") == before + 2


def test_store_db_writes_all_rows_and_replaces_on_rerun(web, run, sec_contact, tmp_path):
    sec_routes(web)
    db = tmp_path / "woden.db"
    _, out, _ = run("insiders", "--days", "2", "--code", "P", "--store-db", str(db))
    assert out["data"]["stored"] == {"db": "woden.db", "table": "insider_filings", "rowsWritten": 5}  # filters do not cut the store
    run("insiders", "--days", "2", "--store-db", str(db))
    con = sqlite3.connect(db)
    assert con.execute("select count(*) from insider_filings").fetchone()[0] == 5
    row = con.execute("select symbol, code, value, source, filed_at from insider_filings where code='P' and shares=2000").fetchone()
    assert row == ("ACME", "P", 51000.0, "sec_form4", "2026-11-02T15:30:45-05:00")
    con.close()


def test_a_missing_index_day_uses_the_current_feed(web, run, sec_contact):
    web.add(TICKERS, reply("company_tickers_acme.json"))
    web.add(INDEX_FRI, R(403, "denied", "text/plain"))
    web.add(FEED, R(200, text("form4_feed.atom"), "application/atom+xml"))
    web.add(FEED_FILING, R(200, text("form4_filing_buy.txt"), "text/plain"))
    code, out, _ = run("insiders", "--days", "2")
    cov = out["data"]["coverage"]
    assert code == 0 and cov["currentFeedUsed"] is True and cov["indexDaysMissing"] == [] and cov["indexDays"] == []
    assert cov["filingsListed"] == 1 and cov["filingsParsed"] == 1  # the Oct 8 entry is older than the window and ignored
    assert web.calls[-2]["query"]["type"] == "4"


def test_old_missing_days_are_reported_not_hidden(web, run, sec_contact):
    sec_routes(web)
    web.add(r"form\.20261005\.idx", R(404, "no", "text/plain"))
    web.add(r"form\.2026100[6-8]\.idx", R(200, text("form4_index_20261102.idx"), "text/plain"))
    _, out, _ = run("insiders", "--days", "6")  # Oct 5 .. Oct 10
    missing = out["data"]["coverage"]["indexDaysMissing"]
    assert [m["day"] for m in missing] == ["2026-10-05"] and missing[0]["reason"] == "HTTP 404 from www.sec.gov"


def test_a_bad_filing_makes_the_result_partial(web, run, sec_contact):
    web.add(TICKERS, reply("company_tickers_acme.json"))
    web.add(INDEX_FRI, R(200, text("form4_index_20261102.idx"), "text/plain"))
    web.add(BUY, R(200, text("form4_filing_buy.txt"), "text/plain"))
    web.add(GRANT, R(200, '<XML><!DOCTYPE x [<!ENTITY a "b">]><ownershipDocument/></XML>', "text/plain"))
    code, out, _ = run("insiders", "--days", "2")
    assert code == 10 and out["ok"] is False and out["complete"] is False
    assert out["data"]["coverage"]["filingsFailed"] == 1 and out["data"]["counts"]["rows"] == 3
    assert out["missing"][0]["source"] == "sec_form4"


def test_sec_failure_falls_back_to_openinsider_and_says_so(web, run, sec_contact):
    web.add(TICKERS, unavailable())
    web.add(OPENINSIDER, R(200, text("openinsider_screener.html"), "text/html"))
    code, out, _ = run("insiders", "--days", "30")
    data = out["data"]
    assert code == 0 and data["source"] == "openinsider"
    assert data["fallback"]["from"] == "sec_form4" and data["fallback"]["tried"] == [{"source": "openinsider", "ok": True}]
    assert out["warnings"][0].startswith("PRIMARY FAILED") and "backup source openinsider" in out["warnings"][0]
    assert any("--store-db" in w for w in out["warnings"]) is False
    assert data["counts"]["rows"] == 2
    r = data["rows"][0]
    assert r["code"] == "P" and r["source"] == "openinsider" and r["symbol"] == "SIRI"
    assert r["accession"] and r["filedAt"].startswith("2026-11-03") and r["price"] == 29.1 and r["value"] > 1e6
    call = next(c for c in web.calls if c["host"] == "openinsider.com")
    assert call["url"].startswith("http://") and call["query"]["fd"] == "30" and call["query"]["cnt"] == "1000"
    assert call["headers"]["User-Agent"] == http.BROWSER_UA


def test_both_backups_then_finviz(web, run, sec_contact):
    web.add(TICKERS, unavailable())
    web.add(OPENINSIDER, unavailable())
    web.add(FINVIZ, R(307, "", "text/html", {"Location": "https://finviz.com/insidertrading?tc=1"}))
    web.add(r"finviz\.com/insidertrading\?tc=1", R(200, text("finviz_insiders.html"), "text/html"))
    web.add(r"finviz\.com/insidertrading\.ashx\?tc=2", R(200, text("finviz_insiders.html"), "text/html"))
    code, out, _ = run("insiders", "--days", "30", "--code", "P")
    data = out["data"]
    assert code == 0 and data["source"] == "finviz"
    assert [(t["source"], t["ok"]) for t in data["fallback"]["tried"]] == [("openinsider", False), ("finviz", True)]
    r = data["rows"][0]
    assert r["code"] == "P" and r["transactionText"] == "Buy" and r["symbol"] == "SIRI" and r["source"] == "finviz"
    assert r["price"] == 30.23 and r["shares"] == 113348 and r["value"] == 3426850
    assert r["filedAt"] == "2026-11-03T21:30:00-05:00" and r["accession"] == "0001193125-26-445930"


def test_all_sources_failing_is_the_primary_error(web, run, sec_contact):
    web.add(TICKERS, unavailable())
    web.add(OPENINSIDER, unavailable())
    web.add(FINVIZ, unavailable())
    code, out, err = run("insiders")
    assert code == 5 and out is None and err["error"] == "source_unavailable"


def test_usage_errors(run, sec_contact):
    assert run("insiders", "--code", "PP")[0] == 2
    assert run("insiders", "--days", "0")[0] == 2
    assert run("insiders", "--symbol", "bad symbol")[0] == 2


def test_backup_parsers_refuse_a_changed_page():
    with pytest.raises(Exception, match="no results table"):
        openinsider.parse("<html></html>")
    with pytest.raises(Exception, match="no insider table"):
        finviz_insiders.parse("<html></html>")
    with pytest.raises(Exception):
        form4.parse_filing("<XML><notOwnership/></XML>", "0000000000-26-000001", 1)


def test_plain_http_is_allowed_for_openinsider_only():
    assert http.check_allowed("GET", "http://openinsider.com/screener").scheme == "http"
    with pytest.raises(Exception):
        http.check_allowed("GET", "http://finviz.com/insidertrading.ashx")
    with pytest.raises(Exception):
        http.check_allowed("GET", "http://www.sec.gov/files/company_tickers.json")
