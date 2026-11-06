"""T6 `bottom-pack`: raw bottom-signal rows, volume pace math, basket breadth, daily history row, forced fallback.

Offline. Yahoo quotes and charts, Finviz, and CBOE are scripted. The E*TRADE bridge is replaced by plain functions.
The fake clock starts Saturday 2026-10-10 12:00 New York; `NOV6_NOON_CT` moves it to Friday 2026-11-06 12:00 CT (13:00 ET, session open).
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from woden_data import etrade_bridge
from woden_data.cache import Cache
from woden_data.commands import bottom_pack
from woden_data.errors import SourceError
from woden_data.sources import finviz_breadth

from ._sources_helpers import cboe_redirect_host, cboe_routes  # noqa: F401  (a fixture is imported)
from .conftest import FIXTURES, START, R, chart_json, rising_rows

NOV6_NOON_CT = (datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc) - START).total_seconds()
NOW = datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc)
QUOTE = r"query1\.finance\.yahoo\.com/v7/finance/quote"
SPY_CUM, QQQ_CUM = 2_100_000, 3_500_000  # avg20 volume is 1,000,000 in the chart fixture


def spot(symbol):
    return {"SPY": 500.0, "RSP": 150.0, "QQQ": 400.0}.get(symbol, 100.0)


def quote_reply(call):
    rows = []
    for symbol in call["query"]["symbols"].split(","):
        rows.append({
            "symbol": symbol, "regularMarketPrice": spot(symbol), "regularMarketPreviousClose": spot(symbol) * 0.99,
            "regularMarketChangePercent": 1.01, "regularMarketTime": int((NOW - timedelta(seconds=30)).timestamp()),
            "marketState": "REGULAR", "regularMarketVolume": {"SPY": SPY_CUM, "QQQ": QQQ_CUM}.get(symbol, 5_000_000),
        })
    return R(200, json.dumps({"quoteResponse": {"result": rows, "error": None}}), "application/json")


def chart_reply(call):
    symbol = call["url"].split("/chart/")[1].split("?")[0]
    start = {"SPY": 400.0, "RSP": 120.0, "QQQ": 300.0}.get(symbol, 50.0)
    return chart_json(rising_rows(260, end="2026-11-05", start_price=start, step=0.1), symbol=symbol)


def chain(near=100.0):
    def opt(strike, kind, volume, oi):
        return {"strikePrice": strike, "volume": volume, "openInterest": oi, "bid": 1.0, "ask": 1.2, "timeStamp": int(NOW.timestamp()),
                "OptionGreeks": {"iv": 0.5, "delta": 0.5}}
    return {"date": "2026-11-06", "expiryType": "WEEKLY", "nearPrice": near, "quoteType": "REALTIME", "timeStamp": int(NOW.timestamp()),
            "pairs": [{"Call": opt(95.0, "CALL", 900, 100), "Put": opt(95.0, "PUT", 50, 400)},
                      {"Call": opt(100.0, "CALL", 3000, 1000), "Put": opt(100.0, "PUT", 100, 0)},
                      {"Call": opt(105.0, "CALL", 10, 0), "Put": opt(105.0, "PUT", 600, 150)}]}


@pytest.fixture
def pack(web, run, monkeypatch, tmp_path, fake_clock):
    """Scripted world for one `bottom-pack` run. Returns a function that runs the command."""
    fake_clock.t = NOV6_NOON_CT
    web.add(r"fc\.yahoo\.com/", R(404, "", "text/plain"))
    web.add(r"query1\.finance\.yahoo\.com/v1/test/getcrumb", R(200, "CRUMB", "text/plain"))
    web.add(QUOTE, quote_reply)
    web.add(r"/v8/finance/chart/", chart_reply)
    web.add(r"finviz\.com/$", R(200, (FIXTURES / "bottom" / "finviz_home.html").read_text(encoding="utf-8"), "text/html"))
    calls = {"chains": [], "quotes": []}

    def option_chains(symbol, expiries, max_dte, today, seconds):
        calls["chains"].append(symbol)
        return etrade_bridge.ChainReply("ok", [chain(spot(symbol))], None, 2)

    def stock_quotes(symbols, seconds):
        calls["quotes"].append(symbols)
        items = [{"symbol": s, "quoteStatus": "REALTIME", "dateTimeUTC": int(NOW.timestamp()),
                  "All": {"totalVolume": {"SPY": SPY_CUM + 1000, "QQQ": QQQ_CUM}[s]}} for s in symbols]
        return etrade_bridge.QuotesReply("ok", items, None, 1)

    monkeypatch.setattr(etrade_bridge, "token_state", lambda: etrade_bridge.ACTIVE)
    monkeypatch.setattr(etrade_bridge, "option_chains", option_chains)
    monkeypatch.setattr(etrade_bridge, "stock_quotes", stock_quotes)

    ws = tmp_path / "ws"
    (ws / "regime").mkdir(parents=True)
    (ws / "regime" / "spdr-sector-map.json").write_text(json.dumps({"symbols": {s: "XLK" for s in ("AAA", "BBB", "CCC", "DDD", "EEE")}}), encoding="utf-8")
    cache = Cache()
    fetched = NOW - timedelta(minutes=5)
    for symbol, end, step in (("AAA", "2026-11-05", 0.1), ("BBB", "2026-11-05", 0.1), ("CCC", "2026-11-05", -0.1), ("DDD", "2026-10-20", 0.1)):
        rows = [{"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "adjClose": r[4], "volume": r[5]}
                for r in rising_rows(260, end=end, start_price=200.0, step=step)]
        cache.save_bars(symbol, "yahoo_chart", rows, {}, 0, fetched)
    cache.close()

    def go(*args):
        code, out, err = run("bottom-pack", "--workspace", str(ws), *args)
        return code, out, err

    go.calls, go.ws, go.tmp, go.web = calls, ws, tmp_path, web
    return go


def test_full_pack_rows_math_and_the_partial_flag(pack):
    code, out, err = pack("--db", str(pack.tmp / "h.db"))
    assert code == 0 and err is None and out["ok"] is True
    data = out["data"]
    assert [r["symbol"] for r in data["indexes"]] == bottom_pack.INDEXES and [r["symbol"] for r in data["drivers"]] == bottom_pack.DRIVERS
    for row in data["indexes"] + data["drivers"] + data["crossAsset"] + data["volumePace"] + data["putCall"]:
        assert {"source", "asOf", "age_sec", "stale"} <= set(row), row.get("symbol")
    spy = data["indexes"][0]
    assert spy["price"] == 500.0 and spy["levels"] == "none" and data["levels"]["status"] == "none"
    assert spy["vsSma200Pct"] is not None and spy["vsSma50Pct"] is not None
    driver = data["drivers"][0]["support"]
    assert driver["low20Close"] is not None and driver["rule"].startswith("computed support") and driver["belowSma50"] is False
    # pace = cumulative / (avg20 x fraction); 13:00 ET - 09:30 = 210 min of 390; the quote is 30 s old
    fraction = (210 - 0.5) / 390
    spy_pace, qqq_pace = data["volumePace"]
    assert spy_pace["avg20Volume"] == 1_000_000 and spy_pace["basis"] == "live"
    assert spy_pace["pace"] == pytest.approx(SPY_CUM / (1_000_000 * fraction), abs=0.002) and spy_pace["recheck"] is False
    assert qqq_pace["pace"] == pytest.approx(QQQ_CUM / (1_000_000 * fraction), abs=0.002) and qqq_pace["recheck"] is True
    assert any("QQQ volume pace" in w for w in out["warnings"])
    assert spy_pace["etradeCheck"]["cumVolume"] == SPY_CUM + 1000 and spy_pace["etradeCheck"]["diffVsMainPct"] == pytest.approx(0.048, abs=0.001)
    rsp = data["breadth"]["rspSpy"]
    assert rsp["ratioToday"] == pytest.approx(150 / 500, abs=1e-5) and rsp["sessionsInAverage"] == 20 and rsp["avg20Ratio"] is not None
    assert data["partial_signal_set"] is True and len(data["missing_signals"]) == 2
    assert any("B1/B3" in m for m in data["missing_signals"])


def test_basket_breadth_counts_fresh_stale_and_missing(pack):
    code, out, _ = pack("--db", str(pack.tmp / "h.db"))
    basket = out["data"]["breadth"]["basket"]
    assert (basket["size"], basket["withBars"], basket["used"], basket["staleExcluded"], basket["noBars"]) == (5, 4, 3, 1, 1)
    assert (basket["above50"], basket["of50"], basket["pctAbove50"], basket["pctAbove200"]) == (2, 3, 66.7, 66.7)
    assert basket["stale"] is True and basket["noBarsSample"] == ["EEE"] and basket["freshRule"].endswith("2026-11-05 or later")
    assert any("uses 3 of 5" in w for w in out["warnings"])
    market = out["data"]["breadth"]["market"]
    assert (market["advancing"], market["declining"], market["newHigh"], market["newLow"]) == (3121, 2337, 69, 361)
    assert market["advRatio"] == pytest.approx(3121 / (3121 + 2337), abs=1e-4) and market["source"] == "finviz_home"


def test_put_call_two_expiries_and_put_walls(pack):
    code, out, _ = pack("--db", str(pack.tmp / "h.db"))
    spy = out["data"]["putCall"][0]
    exp = spy["expiries"][0]
    assert pack.calls["chains"] == ["SPY", "QQQ"] and spy["nearPrice"] == 500.0
    assert (exp["callVolume"], exp["putVolume"], exp["putCallVolume"]) == (3910, 750, 0.19)
    assert (exp["callOpenInterest"], exp["putOpenInterest"], exp["putCallOpenInterest"]) == (1100, 550, 0.5)
    # near price 500: every put strike is below it; the 3 biggest by open interest
    assert spy["putWalls"] == [{"strike": 95.0, "openInterest": 400}, {"strike": 105.0, "openInterest": 150}]


def test_history_row_upserts_one_row_per_day_and_never_nulls_a_value(pack, fake_clock):
    db = pack.tmp / "h.db"
    code, out, _ = pack("--record", "--db", str(db))  # 12:00 CT: too early
    assert out["data"]["history"]["written"] is False and "before 14:55 CT" in out["data"]["history"]["reason"] and not db.exists()
    fake_clock.t = NOV6_NOON_CT + 3 * 3600 + 120  # 15:02 CT, market closed
    code, out, _ = pack("--record", "--db", str(db))
    history = out["data"]["history"]
    assert history["written"] is True and history["action"] == "inserted" and history["date"] == "2026-11-06"
    code, out, _ = pack("--record", "--no-etrade", "--db", str(db))  # a second run the same day; no chains this time
    assert code == 10 and out["data"]["history"]["action"] == "updated"
    con = sqlite3.connect(db)
    rows = con.execute("SELECT date, spy_pc_vol_1, spy_pc_oi_1, qqq_pc_vol_1, vix, adv_ratio, pct_above_sma50, basket_used FROM bottom_history").fetchall()
    con.close()
    assert len(rows) == 1 and rows[0][0] == "2026-11-06"
    assert rows[0][1] == 0.19 and rows[0][2] == 0.5 and rows[0][3] == 0.19  # kept from the first run
    assert rows[0][4] == 100.0 and rows[0][5] == pytest.approx(0.5721, abs=1e-3) and rows[0][6] == 66.7 and rows[0][7] == 3


def test_force_record_writes_at_any_time_and_weekend_record_does_not(pack, fake_clock):
    db = pack.tmp / "f.db"
    code, out, _ = pack("--force-record", "--db", str(db))  # 12:00 CT
    assert out["data"]["history"]["written"] is True and db.exists()
    fake_clock.t = NOV6_NOON_CT + 24 * 3600  # Saturday noon CT
    code, out, err = pack("--record", "--db", str(pack.tmp / "g.db"))
    assert out is not None, err
    assert out["data"]["history"]["written"] is False and "weekend" in out["data"]["history"]["reason"]


def test_force_fallback_vix_from_cboe_prior_close_and_put_call_skipped_by_name(pack, monkeypatch, cboe_redirect_host):
    cboe_routes(pack.web)
    where = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv"
    pack.web.add(r"cdn\.cboe\.com/.*/VIX9D_History", R(307, "", "text/html", {"Location": where}))
    pack.web.add(r"cdn-api\.cboe\.com/.*/VIX9D_History", R(200, "DATE,OPEN,HIGH,LOW,CLOSE\n10/09/2026,1,1,1,13.5\n", "text/csv"))
    raise_if_called = lambda *a, **k: pytest.fail("the E*TRADE chains must not be read under --force-fallback")  # noqa: E731
    monkeypatch.setattr(etrade_bridge, "option_chains", raise_if_called)
    code, out, _ = pack("--force-fallback", "--db", str(pack.tmp / "h.db"))
    assert code == 10 and out["ok"] is False
    vix = out["data"]["vix"]
    assert vix["fallback"]["to"] == "cboe_vix_history" and vix["vix"]["basis"] == "prior_close"
    assert out["data"]["putCall"] == [] and "force-fallback" in out["data"]["putCallNote"]
    reasons = [m["reason"] for m in out["missing"] if m["source"] == "etrade_chains"]
    assert len(reasons) == 2 and all("put/call skipped" in r for r in reasons)


def test_finviz_parser_reads_the_four_blocks_and_refuses_a_changed_page():
    page = (FIXTURES / "bottom" / "finviz_home.html").read_text(encoding="utf-8")
    got = finviz_breadth.parse(page)
    assert (got["advancing"], got["declining"], got["unchangedPct"], got["aboveSma50"], got["belowSma200"]) == (3121, 2337, 2.8, 2070, 3461)
    with pytest.raises(SourceError):
        finviz_breadth.parse("<html>no stats here</html>")
    with pytest.raises(SourceError):
        finviz_breadth.parse(page.replace("Above SMA200 / Below SMA200", "Something else"))


def test_session_fraction_and_closed_basis():
    open_now = datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc)  # 13:00 ET
    frac, basis = bottom_pack.session_fraction(open_now, open_now)
    assert (round(frac, 4), basis) == (round(210 / 390, 4), "live")
    closed = datetime(2026, 11, 6, 22, 0, tzinfo=timezone.utc)  # 17:00 ET
    assert bottom_pack.session_fraction(closed, closed) == (1.0, "last_session")
