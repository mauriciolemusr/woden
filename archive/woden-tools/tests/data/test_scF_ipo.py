"""Lane scF gap 10 and 16: `recent-ipos`, `ipo-watch` (working full-text path, current-filings feed, unfiltered calendar lists), SEC user agent. Offline."""

import json

from woden_data import __version__, http
from woden_data.sources import edgar_current

from ._sources_helpers import sec_contact  # noqa: F401  (a fixture)
from .conftest import R
from .test_calendar import NOV6_NOON_CT, routes, txt, workspace
from .test_quote import QUOTE, crumb_routes

NASDAQ = r"api\.nasdaq\.com/api/ipo/calendar"


def deal(symbol, name, day, price="10.00", deal_id=None):
    return {"dealID": deal_id or f"{symbol}-1", "proposedTickerSymbol": symbol, "companyName": name, "proposedExchange": "NASDAQ Global",
            "proposedSharePrice": price, "sharesOffered": "1,000,000", "pricedDate": day, "dollarValueOfSharesOffered": "$10,000,000", "dealStatus": "Priced"}


def month_reply(priced=(), upcoming=()):
    body = {"data": {"priced": {"rows": list(priced)}, "upcoming": {"upcomingTable": {"rows": list(upcoming)}}, "filed": {"rows": []}, "withdrawn": {"rows": []}}}
    return R(200, json.dumps(body))


def calendar(web, by_month):
    def reply(call):
        return by_month.get(call["query"]["date"]) or month_reply()

    web.add(NASDAQ, reply)


def quotes(web, prices):
    crumb_routes(web)
    result = [{"symbol": s, "regularMarketPrice": p, "regularMarketTime": 1760040000} for s, p in prices.items()]  # 2025-10-09 20:00 UTC? see test
    web.add(QUOTE, R(200, json.dumps({"quoteResponse": {"result": result}})))


def test_recent_ipos_rows_spacs_window_and_price_vs_ipo(web, run):
    calendar(web, {
        "2026-10": month_reply([deal("NEWC", "Newco Inc", "10/06/2026", "20.00"), deal("SPCU", "Big Acquisition Corp", "10/05/2026"), deal("FUTR", "Future Inc", "10/20/2026")]),
        "2026-03": month_reply([deal("OLDC", "Oldco Inc", "03/10/2026", "8.00"), deal("DEAD", "Gone Inc", "03/11/2026", "5.00")]),
        "2025-10": month_reply([deal("TOOOLD", "Too Old Inc", "10/09/2025"), deal("EDGE", "Edge Inc", "10/10/2025", "4.00")]),
    })
    quotes(web, {"NEWC": 25.0, "OLDC": 6.0, "EDGE": 4.4})
    code, out, err = run("recent-ipos")
    assert code == 0 and err is None
    data = out["data"]
    assert data["counts"]["monthsRead"] == 13 and data["window"] == {"months": 12, "from": "2025-10-10", "to": "2026-10-10"}
    assert web.count("ipo/calendar") == 13
    rows = {r["symbol"]: r for r in data["rows"]}
    assert list(rows) == ["NEWC", "DEAD", "OLDC", "EDGE"]  # newest first; FUTR is in the future, TOOOLD is before the window, SPCU is a SPAC
    assert data["counts"]["spacsLeftOut"] == 1 and "SPCU" not in rows
    n = rows["NEWC"]
    assert (n["ipoPrice"], n["currentPrice"], n["pctVsIpo"], n["daysSinceListing"], n["pricedDate"]) == (20.0, 25.0, 25.0, 4, "2026-10-06")
    assert n["source"] == "nasdaq_ipo" and n["asOf"] and n["priceSource"] == "yahoo_quote" and n["sharesOffered"] == 1_000_000 and n["amount"] == 10_000_000
    assert rows["OLDC"]["pctVsIpo"] == -25.0 and rows["OLDC"]["daysSinceListing"] == 214
    assert rows["DEAD"]["currentPrice"] is None and rows["DEAD"]["pctVsIpo"] is None and data["counts"]["noCurrentPrice"] == 1
    assert any("no current price" in w for w in out["warnings"])
    run("recent-ipos", "--include-spacs", "--limit", "2")
    assert web.count("ipo/calendar") == 13  # months come from the cache


def test_recent_ipos_include_spacs_flag(web, run):
    calendar(web, {"2026-10": month_reply([deal("SPCU", "Big Acquisition Corp", "10/05/2026"), deal("NEWC", "Newco Inc", "10/06/2026")])})
    quotes(web, {"NEWC": 11.0, "SPCU": 10.1})
    _, out, _ = run("recent-ipos", "--months", "1", "--include-spacs")
    assert [(r["symbol"], r["spac"]) for r in out["data"]["rows"]] == [("NEWC", False), ("SPCU", True)]


def test_recent_ipos_failed_month_is_named_and_all_failed_is_an_error(web, run):
    def reply(call):
        return R(503, "down", "text/plain") if call["query"]["date"] == "2026-09" else month_reply([deal("NEWC", "Newco Inc", "10/06/2026")])

    web.add(NASDAQ, reply)
    quotes(web, {"NEWC": 11.0})
    code, out, _ = run("recent-ipos", "--months", "2")
    assert code == 10 and out["missing"] == [{"source": "nasdaq_ipo", "item": "2026-09", "reason": out["missing"][0]["reason"]}]
    assert [r["symbol"] for r in out["data"]["rows"]] == ["NEWC"]
    web.routes.clear()
    web.add(NASDAQ, R(503, "down", "text/plain"))
    code, out, err = run("recent-ipos", "--months", "2", "--no-cache")
    assert code != 0 and out is None and err["error"]


def test_recent_ipos_force_fallback_skips_yahoo(web, run):
    calendar(web, {"2026-10": month_reply([deal("NEWC", "Newco Inc", "10/06/2026")])})
    code, out, _ = run("recent-ipos", "--months", "1", "--force-fallback")
    assert code == 0 and web.count("finance.yahoo.com") == 0 and out["data"]["priceSource"] == "none"
    assert out["data"]["rows"][0]["currentPrice"] is None and any("skipped (--force-fallback)" in w for w in out["warnings"])


ATOM = """<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Latest Filings</title>
<entry><title>S-1 - EXOZYMES INC. (0002010788) (Filer)</title><link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/2010788/000149315226050521/0001493152-26-050521-index.htm"/>
<summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-11-06 &lt;b&gt;AccNo:&lt;/b&gt; 0001493152-26-050521 &lt;b&gt;Size:&lt;/b&gt; 776 KB</summary><updated>2026-11-06T17:12:15-05:00</updated></entry>
<entry><title>S-1/A - Anthropic, PBC (0002130357) (Filer)</title><link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/2130357/x-index.htm"/>
<summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-11-06 &lt;b&gt;AccNo:&lt;/b&gt; 0001628280-26-068999 &lt;b&gt;Size:&lt;/b&gt; 1 MB</summary><updated>2026-11-06T18:00:00-05:00</updated></entry>
<entry><title>8-K - Some Co (0000000001) (Filer)</title><link rel="alternate" href="https://www.sec.gov/x"/>
<summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-11-06 &lt;b&gt;AccNo:&lt;/b&gt; 0000000001-26-000001</summary><updated>2026-11-06T18:00:00-05:00</updated></entry>
<entry><title>not a filing title</title></entry>
</feed>"""


def test_ipo_watch_current_filings_lists_and_the_working_fulltext_path(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")))
    web.routes[:] = [r for r in web.routes if "browse-edgar" not in r[0].pattern and "ipo/calendar" not in r[0].pattern]
    web.add(r"browse-edgar\?.*action=getcurrent", R(200, ATOM, "application/atom+xml"))
    web.add(r"browse-edgar\?.*action=getcompany", R(200, txt("company_search_empty.xml"), "application/atom+xml"))
    web.add(NASDAQ, month_reply(priced=[deal("NEWC", "Newco Inc", "11/02/2026")], upcoming=[
        {"dealID": "U1", "proposedTickerSymbol": "RZRA", "companyName": "Rezera Inc.", "proposedSharePrice": "11.00-13.00", "expectedPriceDate": "11/12/2026"}]))
    code, out, _ = run("ipo-watch", "--workspace", str(ws))
    assert code == 0
    data = out["data"]
    fts = next(c for c in web.calls if c["host"] == "efts.sec.gov")
    assert "/LATEST/search-index" in fts["url"]  # the old LatestSearch/rest path answered 403 for every user agent
    assert data["currentFilingCount"] == 2 and {r["accn"] for r in data["currentFilings"]} == {"0001493152-26-050521", "0001628280-26-068999"}
    ant = next(r for r in data["currentFilings"] if r["cik"] == 2130357)
    assert ant["form"] == "S-1/A" and ant["watch"] == "Anthropic" and ant["key"] == "ANT" and ant["source"] == "sec_edgar_current"
    assert next(r for r in data["currentFilings"] if r["cik"] == 2010788)["watch"] is None
    assert [r["symbol"] for r in data["ipoUpcoming"]] == ["RZRA"] and data["ipoCalendar"] == []  # watched-name rows stay empty
    assert any(s["source"] == "sec_edgar_current" and s["status"] == "ok" for s in data["sources"])
    forms = sorted(c["query"]["type"] for c in web.calls if c["query"].get("action") == "getcurrent")
    assert forms == ["424B4", "F-1", "S-1", "S-1/A"]


def test_ipo_watch_current_feed_failure_is_named_not_silent(web, run, sec_contact, tmp_path, fake_clock):
    fake_clock.t = NOV6_NOON_CT
    ws = workspace(tmp_path)
    routes(web, efts=R(200, txt("edgar_fts_anthropic.json")))
    web.routes[:] = [r for r in web.routes if "browse-edgar" not in r[0].pattern]
    web.add(r"browse-edgar\?.*action=getcurrent", R(503, "down", "text/plain"))
    web.add(r"browse-edgar\?.*action=getcompany", R(200, txt("company_search_empty.xml"), "application/atom+xml"))
    code, out, _ = run("ipo-watch", "--workspace", str(ws))
    assert code == 10 and any(m["source"] == "sec_edgar_current" for m in out["missing"])
    assert out["data"]["currentFilings"] == [] and out["data"]["filingCount"] > 0  # the other sources still answered


def test_edgar_current_parser_keeps_filings_and_refuses_other_shapes():
    rows = edgar_current.parse(ATOM)
    assert [(r["form"], r["cik"], r["filed"]) for r in rows] == [("S-1", 2010788, "2026-11-06"), ("S-1/A", 2130357, "2026-11-06"), ("8-K", 1, "2026-11-06")]
    assert edgar_current.parse('<feed xmlns="http://www.w3.org/2005/Atom"></feed>') == []
    for bad in ("<html/>", "<!DOCTYPE x [<!ENTITY a 'b'>]><feed/>"):
        try:
            edgar_current.parse(bad)
        except Exception as error:  # SourceError
            assert type(error).__name__ == "SourceError"
        else:
            raise AssertionError("a bad shape must raise")


def test_sec_user_agent_form_is_the_placeholder_contact_with_a_version(monkeypatch):
    """Gap 16: the SEC fair-access rule needs a user agent that names the tool and a contact. The current form meets it."""
    monkeypatch.setenv("WODEN_DATA_SEC_CONTACT", "Woden research tool (no-reply@woden.local)")
    for host in ("www.sec.gov", "data.sec.gov", "efts.sec.gov"):
        ua = http.user_agent(http.HOSTS[host])
        assert ua == f"woden-tools/{__version__} (Woden research tool (no-reply@woden.local))"
    assert http.user_agent(http.HOSTS["finviz.com"]).startswith("Mozilla/5.0")  # browser hosts keep the browser form
    assert http.user_agent(http.HOSTS["cdn.finra.org"]).startswith("Mozilla/5.0")
