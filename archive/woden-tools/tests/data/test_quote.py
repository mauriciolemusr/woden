"""`quote` and the Yahoo cookie + crumb in the HTTP client; named E*TRADE backup."""

import pytest

from woden_data import etrade_bridge, http
from woden_data.sources import yahoo_quote

from ._sources_helpers import reply, text, unavailable
from .conftest import R

COOKIE = r"fc\.yahoo\.com/"
CRUMB = r"query1\.finance\.yahoo\.com/v1/test/getcrumb"
QUOTE = r"query1\.finance\.yahoo\.com/v7/finance/quote"


def crumb_routes(web, crumb="FAKECRUMB1"):
    web.add(COOKIE, R(404, "", "text/plain"))
    web.add(CRUMB, R(200, crumb, "text/plain"))


def test_rows_carry_source_asof_and_the_one_computed_ratio(web, run):
    crumb_routes(web)
    web.add(QUOTE, reply("yahoo_quote.json"))
    code, out, err = run("quote", "amd,gme,nope")
    assert code == 10 and err is None  # NOPE is not in the reply: partial, named
    assert out["missing"] == [{"symbol": "NOPE", "source": "yahoo_quote", "reason": "symbol not in the reply"}]
    data = out["data"]
    amd, gme = data["rows"]
    assert data["source"] == "yahoo_quote" and data["fallback"] is None
    assert (amd["symbol"], amd["price"], amd["volume"], amd["avgVolume3m"], amd["relativeVolume3m"]) == ("AMD", 483.9, 32000000, 20000000, 1.6)
    assert amd["marketCap"] == 789954625536 and amd["fiftyTwoWeekHigh"] == 658.52 and amd["source"] == "yahoo_quote" and amd["asOf"]
    assert amd["priceTime"] == "2026-11-03T21:00:02+00:00"
    assert gme["relativeVolume3m"] is None and gme["delayMinutes"] == 15 and gme["forwardPE"] is None  # average 0: no ratio
    assert any("delayed" in w for w in out["warnings"])


def test_symbols_may_be_space_or_comma_separated_and_yahoo_rows_carry_the_delay_warning(web, run):
    crumb_routes(web)
    web.add(QUOTE, reply("yahoo_quote.json"))
    code, out, _ = run("quote", "amd", "gme,nope", "--timeout", "30")
    assert code == 10 and [r["symbol"] for r in out["data"]["rows"]] == ["AMD", "GME"]
    assert out["missing"][0]["symbol"] == "NOPE" and web.calls[-1]["query"]["symbols"] == "AMD,GME,NOPE"
    assert any("delayed 15-20 minutes" in w for w in out["warnings"])


def test_the_crumb_is_fetched_once_and_sent_with_the_cookie_session(web, run):
    crumb_routes(web)
    web.add(QUOTE, reply("yahoo_quote.json"))
    run("quote", "AMD")
    urls = [c["url"] for c in web.calls]
    assert [c["host"] for c in web.calls] == ["fc.yahoo.com", "query1.finance.yahoo.com", "query1.finance.yahoo.com"]
    assert "getcrumb" in urls[1] and web.calls[2]["query"] == {"symbols": "AMD", "crumb": "FAKECRUMB1"}
    assert web.calls[2]["headers"]["User-Agent"] == http.BROWSER_UA


def test_a_401_refreshes_the_crumb_once(web, run):
    web.add(COOKIE, R(404, "", "text/plain"))
    web.add(CRUMB, R(200, "OLDCRUMB", "text/plain"), R(200, "NEWCRUMB", "text/plain"))
    web.add(QUOTE, R(401, '{"finance":{"error":{"description":"Invalid Crumb"}}}'), reply("yahoo_quote.json"))
    code, out, _ = run("quote", "AMD,GME")
    assert code == 0 and out["data"]["counts"]["rows"] == 2
    assert [c["query"].get("crumb") for c in web.calls if "/v7/" in c["url"]] == ["OLDCRUMB", "NEWCRUMB"]


def test_a_bad_crumb_reply_is_a_shape_error(web, run):
    web.add(COOKIE, R(404, "", "text/plain"))
    web.add(CRUMB, R(200, "<html>nope</html>", "text/plain"))
    code, out, err = run("quote", "AMD")
    assert code == 6 and out is None and "crumb" in err["reason"]


def test_yahoo_failure_uses_the_named_etrade_backup(web, run, monkeypatch):
    crumb_routes(web)
    web.add(QUOTE, unavailable())
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    item = {"symbol": "AMD", "quoteStatus": "REALTIME", "dateTimeUTC": 1793739596, "delayed": False,
            "All": {"lastTrade": 483.9, "bid": 483.8, "ask": 484.0, "totalVolume": 32000000, "averageVolume": 16000000,
                    "high52": 658.52, "low52": 76.48, "marketCap": 7.9e11, "pe": 123.4}}
    monkeypatch.setattr(etrade_bridge, "stock_quotes", lambda symbols, seconds: etrade_bridge.QuotesReply("ok", [item], None, 1))
    code, out, _ = run("quote", "AMD")
    row = out["data"]["rows"][0]
    assert code == 0 and out["data"]["source"] == "etrade_quotes" and out["data"]["fallback"]["from"] == "yahoo_quote"
    assert out["warnings"][0].startswith("PRIMARY FAILED") and "etrade_quotes" in out["warnings"][0]
    assert (row["price"], row["bid"], row["relativeVolume3m"], row["source"], row["forwardPE"]) == (483.9, 483.8, 2.0, "etrade_quotes", None)


def test_both_sources_failing_is_the_yahoo_error(web, run, monkeypatch):
    crumb_routes(web)
    web.add(QUOTE, unavailable())
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: "DEAD")
    code, out, err = run("quote", "AMD")
    assert code == 5 and out is None and err["error"] == "source_unavailable"


def test_usage_errors(run):
    assert run("quote")[0] == 2
    assert run("quote", "bad symbol")[0] == 2
    assert run("quote", ",".join(f"A{i}" for i in range(101)))[0] == 2


def test_quote_shape_check():
    with pytest.raises(Exception, match="no result list"):
        yahoo_quote.check({"quoteResponse": {}})
