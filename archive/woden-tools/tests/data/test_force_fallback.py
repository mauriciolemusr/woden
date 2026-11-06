"""`--force-fallback` on the source tools: the primary is never called, the backup is named in the output (T9).

Every primary route answers 503 and every test asserts that the primary got no request.
"""

import pytest

from woden_data import etrade_bridge

from ._sources_helpers import cboe_redirect_host, reply, sec_contact, text, unavailable  # noqa: F401  (fixtures)
from .conftest import R, chart_reply
from .test_sources_macro import QUOTE as YAHOO_QUOTE_URL
from .test_sources_macro import cboe_routes, cboe_vix9d, treasury, yahoo_crumb
from .test_sources_fundamentals import sec_web

DAY = 86400


def named(out, *names):
    """The first warning says the primary was skipped, and every name is in the output."""
    first = out["warnings"][0]
    assert "skipped (--force-fallback)" in first
    blob = str(out["data"]) + " ".join(out["warnings"])
    for name in names:
        assert name in first and name in blob


def test_macro_uses_the_cboe_history_and_skips_live_yahoo(web, run, cboe_redirect_host):
    yahoo_crumb(web)
    web.add(YAHOO_QUOTE_URL, unavailable())
    cboe_routes(web)
    cboe_vix9d(web)
    treasury(web)
    code, out, _ = run("macro", "--force-fallback")
    data = out["data"]
    assert code == 0 and web.count("query1.finance.yahoo.com") == 0
    named(out, "cboe_vix_history", "yahoo_quote")
    assert data["fallback"]["to"] == "cboe_vix_history" and data["vix"]["basis"] == "prior_close"
    assert any("us_treasury_par_yield has no backup source" in w for w in out["warnings"])


def test_quote_uses_etrade_and_skips_yahoo(web, run, monkeypatch):
    web.add(r"yahoo\.com", unavailable())
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    item = {"symbol": "AMD", "quoteStatus": "REALTIME", "dateTimeUTC": 1793739596, "delayed": False,
            "All": {"lastTrade": 483.9, "totalVolume": 32000000, "averageVolume": 16000000}}
    monkeypatch.setattr(etrade_bridge, "stock_quotes", lambda symbols, seconds: etrade_bridge.QuotesReply("ok", [item], None, 1))
    code, out, _ = run("quote", "AMD", "--force-fallback")
    assert code == 0 and web.calls == []
    named(out, "etrade_quotes", "yahoo_quote")
    assert out["data"]["source"] == "etrade_quotes" and out["data"]["rows"][0]["price"] == 483.9


def test_quote_without_a_backup_answer_is_an_error_and_never_uses_yahoo(web, run, monkeypatch):
    web.add(r"yahoo\.com", unavailable())
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: "DEAD")
    code, out, err = run("quote", "AMD", "--force-fallback")
    assert code == 5 and out is None and "etrade_quotes" in err["reason"] and web.calls == []


def test_insiders_goes_straight_to_openinsider(web, run, sec_contact):
    web.add(r"sec\.gov", unavailable())
    web.add(r"openinsider\.com/screener", R(200, text("openinsider_screener.html"), "text/html"))
    code, out, _ = run("insiders", "--days", "30", "--force-fallback")
    assert code == 0 and web.count("sec.gov") == 0
    named(out, "openinsider", "sec_form4")
    assert out["data"]["source"] == "openinsider" and out["data"]["fallback"]["tried"] == [{"source": "openinsider", "ok": True}]


def test_fundamentals_reads_only_the_stale_cache(web, run, sec_contact, fake_clock):
    sec_web(web)
    assert run("fundamentals", "ACME")[0] == 0  # fills the cache
    web.calls.clear()
    fake_clock.t += 3 * DAY  # the 1 day facts TTL has passed
    code, out, _ = run("fundamentals", "ACME", "--force-fallback")
    data = out["data"]
    assert code == 0 and web.calls == []
    named(out, "cache")
    assert data["stale"] is True and data["fallback"]["to"] == "sec_companyfacts (cache)" and data["forwardPe"] is None
    assert data["revenueTtm"] is not None and any("forwardPe" in w for w in out["warnings"])


def test_bars_and_technicals_read_the_stored_bars_and_say_stale(yahoo, run, fake_clock):
    assert run("bars", "GME")[0] == 0  # fills the cache
    yahoo.calls.clear()
    fake_clock.t += 30 * DAY
    code, out, _ = run("bars", "GME", "--force-fallback", "--range", "1y")
    assert code == 0 and yahoo.calls == []
    named(out, "local cache")
    assert out["data"]["stale"] is True and out["data"]["fallback"]["to"] == "local_cache" and out["data"]["count"] > 100
    assert any("STALE (not refreshed)" in w for w in out["warnings"])
    code, out, _ = run("technicals", "GME", "--force-fallback")
    assert code == 0 and yahoo.calls == [] and out["data"]["stale"] is True and out["data"]["fallback"]["to"] == "local_cache"
    named(out, "local cache")


def test_bars_without_stored_data_says_no_backup_source(web, run):
    web.add(r"yahoo\.com", unavailable())
    for tool in ("bars", "technicals"):
        code, out, err = run(tool, "GME", "--force-fallback")
        assert code == 5 and out is None and "no backup source" in err["reason"]
    assert web.calls == []


def test_sentiment_reads_the_other_two_sources(web, run):
    web.add(r"apewisdom\.io", unavailable())
    web.add(r"api\.stocktwits\.com/api/2/streams/symbol/\w+\.json", reply("stocktwits_gme.json"))
    for sub in ("wallstreetbets", "stocks", "options"):
        web.add(rf"www\.reddit\.com/r/{sub}/new/\.rss", reply(f"reddit_{sub}.xml", "application/atom+xml"))
    code, out, _ = run("sentiment", "GME", "--force-fallback")
    data = out["data"]
    assert web.count("apewisdom") == 0 and data["apewisdom"] is None
    named(out, "stocktwits", "reddit_rss", "apewisdom")
    assert data["stocktwits"]["messages"] == 30 and data["fallback"]["to"] == ["stocktwits", "reddit_rss"]
    assert code in (0, 10)  # Reddit may rate-limit the 2nd and 3rd feed (exit 10); the skipped primary is not a failure


def test_unusual_volume_uses_yahoo_bars_for_the_symbols_and_needs_them(web, run):
    web.add(r"finviz\.com", unavailable())
    web.add(r"/chart/GME\?", chart_reply("GME"))
    code, out, _ = run("unusual-volume", "--symbols", "gme", "--force-fallback")
    assert code == 0 and web.count("finviz.com") == 0
    named(out, "yahoo_bars", "finviz_screener")
    assert out["data"]["source"] == "yahoo_bars" and out["data"]["fallback"]["to"] == "yahoo_bars"
    code, out, err = run("unusual-volume", "--force-fallback")
    assert code == 2 and out is None and "no backup source" in err["reason"] and web.count("finviz.com") == 0


def test_unusual_options_has_no_backup_and_fails_loud(web, run, monkeypatch):
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    monkeypatch.setattr(etrade_bridge, "option_chains", lambda *a, **k: pytest.fail("the primary was called"))
    code, out, err = run("unusual-options", "--symbols", "TST", "--force-fallback")
    assert code == 5 and out is None and "no backup source" in err["reason"] and web.calls == []


def test_earnings_asks_etrade_per_symbol_and_skips_nasdaq(web, run, monkeypatch):
    web.add(r"nasdaq\.com", unavailable())
    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    from datetime import date

    dates = {"AMD": date(2026, 10, 14), "KO": date(2027, 2, 1)}
    monkeypatch.setattr(
        etrade_bridge, "next_earning_date",
        lambda symbol, seconds: etrade_bridge.Reply("ok", dates[symbol], "x", "REALTIME", None, 1),
    )
    code, out, _ = run("earnings", "--symbols", "AMD,KO", "--from", "2026-10-12", "--to", "2026-10-16", "--force-fallback")
    data = out["data"]
    assert code == 0 and web.calls == []
    named(out, "etrade_quotes", "nasdaq_earnings")
    assert [(r["symbol"], r["date"], r["time"]) for r in data["rows"]] == [("AMD", "2026-10-14", None)]
    assert data["notInRange"] == ["KO"] and data["source"] == "etrade_quotes"
    code, out, err = run("earnings", "--force-fallback")
    assert code == 2 and out is None and "no backup source" in err["reason"] and web.calls == []
