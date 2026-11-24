"""Lane v2-L2: `market-now`, `ticker-now`, the driver map, the put/call source and the MCP tools. Offline.

The sources are replaced by plain functions. The clock is Monday 2026-11-23 10:00 New York (session open).
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from woden_data import drivers as drv
from woden_data.commands import bottom_pack, market_now, ticker_now
from woden_data.core import Result
from woden_data.errors import HostNotAllowed, SourceError
from woden_data.sources import putcall
from woden_mcp import tools

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # Monday 10:00 ET, 09:00 CT
STAMP = int((NOW - timedelta(seconds=20)).timestamp())
SECTOR_MAP = {"XOM": "XLE", "NVDA": "XLK", "JPM": "XLF", "KO": "XLP"}


def item(symbol, last, prev, pct, kind="EQ", ts=STAMP, volume=1_000_000, avg=2_000_000, ext=None):
    detail = {"lastTrade": last, "previousClose": prev, "changeClosePercentage": pct, "totalVolume": volume,
              "averageVolume": avg, "high52": last * 1.2, "low52": last * 0.7, "timeOfLastTrade": ts, "companyName": symbol + " CO",
              "nextEarningDate": ""}
    if ext:
        detail["ExtendedHourQuoteDetail"] = ext
    return {"symbol": symbol, "quoteStatus": "REALTIME", "dateTimeUTC": ts, "All": detail, "Product": {"symbol": symbol, "securityType": kind}}


def row(symbol, last, prev, pct, kind="EQ", **kw):
    return drv.etrade_row(item(symbol, last, prev, pct, kind, **kw), NOW)


class Ctx:
    no_cache = True
    http = None
    cache = None
    deadline = SimpleNamespace(remaining=lambda: 30.0)

    def now(self):
        return NOW


# ---------- put/call source ----------

CBOE_PAGE = (r'<script>self.__next_f.push([1,"25:[\"$\",null,{\"data\":{\"optionsData\":{\"ratios\":['
             r'{\"name\":\"TOTAL PUT/CALL RATIO\",\"value\":\"0.94\"},{\"name\":\"INDEX PUT/CALL RATIO\",\"value\":\"1.21\"},'
             r'{\"name\":\"EXCHANGE TRADED PRODUCTS PUT/CALL RATIO\",\"value\":\"1.13\"},{\"name\":\"EQUITY PUT/CALL RATIO\",\"value\":\"0.55\"}]},'
             r'\"selectedDate\":\"2026-11-23\",\"minDate\":\"2019-10-07\"}}])</script>')


def test_cboe_page_parses_ratios_and_trade_date():
    got = putcall.parse_daily(CBOE_PAGE)
    assert got == {"date": "2026-11-23", "total": 0.94, "index": 1.21, "etp": 1.13, "equity": 0.55}


def test_cboe_page_shape_change_is_an_error_not_a_zero():
    with pytest.raises(SourceError):
        putcall.parse_daily(CBOE_PAGE.replace("EQUITY PUT/CALL RATIO", "EQUITY RATIO"))
    with pytest.raises(SourceError):
        putcall.parse_daily("<html>nothing here</html>")


# ---------- driver map ----------

def test_driver_map_energy_has_crude_semis_have_smh_banks_have_the_ten_year():
    assert drv.drivers_for("XOM", SECTOR_MAP)["drivers"] == [("crude", "direct")]
    assert drv.drivers_for("NVDA", SECTOR_MAP)["drivers"] == [("semis", "direct")]
    assert ("y10", "direct") in drv.drivers_for("JPM", SECTOR_MAP)["drivers"]
    assert drv.drivers_for("DAL", SECTOR_MAP)["drivers"] == [("crude", "inverse")]


def test_driver_map_unknown_symbol_says_why_and_staples_have_no_driver():
    plan = drv.drivers_for("ZZZZ", SECTOR_MAP)
    assert plan["drivers"] == [] and "not in the sector map" in plan["reason"]
    ko = drv.drivers_for("KO", SECTOR_MAP)
    assert ko["sector"] == "XLP" and ko["drivers"] == [] and "no driver" in ko["reason"]


def test_etrade_row_uses_trade_time_marks_after_hours_and_never_zero():
    after = int((NOW - timedelta(hours=5)).timestamp())
    ext = {"lastPrice": 724.2, "percentChange": 4.99, "timeOfLastTrade": after + 3600, "quoteStatus": "EH_CLOSED"}
    r = drv.etrade_row(item("SPY", 722.29, 689.81, 4.71, ts=after, ext=ext), NOW)
    assert r["asOf"].startswith("2026-11-23T05:00:00") or r["asOf"].startswith("2026-11-23T04")  # CT, the trade time
    assert r["extended"]["price"] == 724.2 and r["source"] == "etrade_quotes"
    assert drv.etrade_row(item("ZZZ", 0.0, 0.0, 0.0), NOW)["price"] is None  # 0 is not a price


def test_tnx_is_scaled_to_percent_only_for_etrade_rows():
    tnx = row("TNX", 49.18, 49.12, 0.12, kind="INDX")
    assert drv.scaled(tnx, drv.DRIVERS["y10"])["price"] == 4.918
    yahoo = dict(tnx, source=drv.YAHOO, price=4.918)
    assert drv.scaled(yahoo, drv.DRIVERS["y10"])["price"] == 4.918
    assert drv.scaled(None, drv.DRIVERS["y10"]) is None


def test_live_quotes_falls_back_to_yahoo_for_futures_and_missing_symbols(monkeypatch):
    monkeypatch.setattr(drv, "etrade_quotes", lambda s, n, sec: ({"SPY": row("SPY", 700, 690, 1.45)}, None))
    seen = {}

    def fake_yahoo(ctx, symbols, now):
        seen["asked"] = symbols
        return {"CL=F": {"symbol": "CL=F", "price": 80.0, "source": drv.YAHOO}, "^TNX": {"symbol": "^TNX", "price": 4.9, "source": drv.YAHOO}}, None

    monkeypatch.setattr(drv, "yahoo_quotes", fake_yahoo)
    rows, notes, problems = drv.live_quotes(Ctx(), ["SPY", "TNX"], ["CL=F"], NOW)
    assert set(seen["asked"]) == {"CL=F", "^TNX"}  # TNX is asked by its Yahoo name
    assert rows["TNX"]["source"] == drv.YAHOO and rows["SPY"]["source"] == "etrade_quotes" and notes["yahooBackupFor"] == ["TNX"]


# ---------- market-now ----------

def test_today_line_matches_the_design_wording():
    spy = row("SPY", 722.29, 689.81, 4.71, ts=int(datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc).timestamp()))
    assert market_now.today_line(spy) == "SPY UP 4.7% vs Friday 11/20 close"
    down = dict(spy, changePct=-1.26)
    assert market_now.today_line(down).startswith("SPY DOWN 1.3% vs Friday 11/20 close")
    assert market_now.today_line(None).startswith("MISSING:")


def test_sector_returns_use_completed_closes_and_the_live_price(monkeypatch):
    rows = [{"date": f"2026-11-{d:02d}", "close": 100.0 + i, "volume": 1} for i, d in enumerate(range(2, 21))]
    monkeypatch.setattr(market_now.bardata, "load", lambda ctx, s: SimpleNamespace(rows=rows, source="yahoo_chart"))
    got = market_now._returns(Ctx(), "XLK", 120.0, "2026-11-23", NOW)  # session not in the bars yet: base = close 5 back
    assert got["ret5"] == round((120.0 / rows[-5]["close"] - 1) * 100, 2)
    assert got["ret20"] is None  # only 19 completed bars
    after = market_now._returns(Ctx(), "XLK", 118.0, rows[-1]["date"], NOW)  # price is the last completed close: one more back
    assert after["ret5"] == round((118.0 / rows[-6]["close"] - 1) * 100, 2)


def _patch_sources(monkeypatch, quotes, cboe_ok=False):
    monkeypatch.setattr(market_now.drv, "live_quotes", lambda ctx, e, y, now: (quotes, {}, []))
    bars = [{"date": f"2026-10-{d:02d}", "close": 100.0, "volume": 1} for d in range(1, 29) if datetime(2026, 10, d).weekday() < 5]
    monkeypatch.setattr(market_now.bardata, "load", lambda ctx, s: SimpleNamespace(rows=bars, source="yahoo_chart"))
    monkeypatch.setattr(market_now.bottom_pack, "basket_breadth", lambda *a, **k: (
        {"source": "bars_cache", "basket": "map.json", "asOf": "2026-11-23T08:00:00-06:00", "pctAbove50": 40.0, "pctAbove200": 60.0,
         "used": 100, "size": 500, "stale": True}, None))
    info = SimpleNamespace(fetched_at=NOW)
    monkeypatch.setattr(market_now.finviz_breadth, "read", lambda ctx: ({"advancing": 4000, "declining": 1000, "newHigh": 50, "newLow": 20,
                                                                         "aboveSma50Pct": 55.0}, info))
    monkeypatch.setattr(market_now.treasury, "read", lambda ctx, today, w: {"asOf": "2026-11-20", "y2": 4.6, "y10": 4.9, "spread10y2y": 0.3})
    if cboe_ok:
        monkeypatch.setattr(market_now.putcall, "read_cboe", lambda ctx: {"source": "cboe_daily_page", "asOf": "2026-11-23",
                                                                        "ratios": {"total": 0.94, "index": 1.2, "equity": 0.55}})
    else:
        def refuse(ctx):
            raise HostNotAllowed("host www.cboe.com is not on the allowlist")
        monkeypatch.setattr(market_now.putcall, "read_cboe", refuse)
    monkeypatch.setattr(market_now.putcall, "chains", lambda syms, now, sec: ([{
        "symbol": "SPY", "source": "etrade_chains", "asOf": "2026-11-23T08:59:00-06:00",
        "expiries": [{"expiry": "2026-11-24", "putCallVolume": 0.9, "putCallOpenInterest": 1.1}]}], []))
    monkeypatch.setattr(market_now.market_headlines, "run", lambda args, ctx: Result({"rows": [
        {"published_at": "2026-11-23T08:00:00-06:00", "title": "Stocks rally", "publisher": "Wire", "source": "nasdaq_rss"}],
        "sources": [{"source": "nasdaq_rss", "ok": True, "fetchedAt": "2026-11-23T08:59:00-06:00"}], "notice": "data"}))
    monkeypatch.setattr(market_now.econ_calendar, "collect", lambda ctx, a, b, f: {"rows": [], "missing": [], "warnings": []})


def full_quotes():
    q = {}
    for s in market_now.INDEXES + market_now.SECTORS:
        q[s] = row(s, 100.0, 99.0, 1.01)
    for s, v in (("VIX", 20.0), ("VIX9D", 19.0), ("VIX3M", 22.0)):
        q[s] = row(s, v, v, 0.0, kind="INDX")
    q["TNX"] = row("TNX", 49.0, 48.0, 2.0, kind="INDX")
    for s in ("UUP", "HYG", "LQD", "USO", "GLD"):
        q[s] = row(s, 50.0, 49.0, 2.0)
    for s in market_now.FUTURES:
        q[s] = dict(row(s, 10.0, 9.0, 11.0), source=drv.YAHOO)
    return q


def args(**kw):
    return SimpleNamespace(**{"workspace": None, "no_bars": False, "refresh_breadth": 0, **kw})


def test_market_now_every_block_has_source_and_asof_and_a_missing_cboe_is_named(monkeypatch):
    _patch_sources(monkeypatch, full_quotes())
    result = market_now.run(args(), Ctx())
    data = result.data
    assert [b["name"] for b in data["blocks"]] == ["indexes", "sectors", "breadth", "risk", "drivers", "news", "calendar"]
    assert all(b["status"] == "ok" and b["source"] and b["asOf"] for b in data["blocks"])
    assert result.missing == []
    text = "\n".join(data["text"])
    assert "MISSING: put/call part: CBOE daily page" in text  # the allowlist gap is printed, not hidden
    assert data["risk"]["volRatios"]["regime"] == "contango" and data["risk"]["tenYear"]["price"] == 4.9
    assert "LOW COVERAGE" in text and any("LOW COVERAGE" in w for w in result.warnings)


def test_market_now_missing_quotes_become_missing_lines_never_zero(monkeypatch):
    quotes = {k: v for k, v in full_quotes().items() if k not in ("USO", "GLD", "ES=F", "NQ=F", "CL=F", "GC=F", "XLE")}
    del quotes["VIX9D"]
    _patch_sources(monkeypatch, quotes)
    result = market_now.run(args(), Ctx())
    assert result.data["drivers"]["status"] == "MISSING"
    assert [m["item"] for m in result.missing] == ["drivers"]
    text = "\n".join(result.data["text"])
    assert "MISSING: DRIVERS" in text and "MISSING: XLE" not in text and "XLE" not in "".join(r["symbol"] for r in result.data["sectors"]["rows"])
    assert result.data["sectors"]["missingSymbols"] == ["XLE"]
    assert "VIX9D (no quote)" in " ".join(result.data["risk"]["missingParts"])


def test_market_now_spy_extended_hours_are_in_the_today_line(monkeypatch):
    q = full_quotes()
    ext = {"lastPrice": 724.0, "percentChange": 4.9, "timeOfLastTrade": STAMP + 5, "quoteStatus": "EH_CLOSED"}
    q["SPY"] = row("SPY", 722.29, 689.81, 4.71, ts=STAMP - 3600, ext=ext)
    _patch_sources(monkeypatch, q)
    line = market_now.run(args(), Ctx()).data["todayLine"]
    assert line.startswith("SPY UP 4.7% vs Friday 11/20 close") and "extended hours 724.00" in line


# ---------- ticker-now ----------

def test_ticker_driver_line_xom_has_the_crude_line(monkeypatch):
    rows = {"USO": row("USO", 66.0, 69.0, -4.4), "CL=F": dict(row("CL=F", 79.6, 80.2, -0.7), source=drv.YAHOO), "XLE": row("XLE", 90.0, 91.0, -1.0)}
    monkeypatch.setattr(ticker_now.drv, "live_quotes", lambda ctx, e, y, now: (rows, {}, []))
    block = ticker_now.driver_block(Ctx(), "XOM", row("XOM", 156.9, 160.0, -1.9), SECTOR_MAP, None, NOW)
    assert block["status"] == "ok"
    assert block["line"].startswith("DRIVER (oil): crude oil (USO) 66.00 -4.40% [etrade_quotes")
    assert "futures CL=F 79.60 -0.70% [yahoo_quote" in block["line"] and "sector XLE -1.00%" in block["line"] and "XOM -1.90%" in block["line"]


def test_ticker_driver_line_always_prints_even_for_an_unknown_symbol():
    block = ticker_now.driver_block(Ctx(), "ZZZZ", None, SECTOR_MAP, None, NOW)
    assert block["line"].startswith("DRIVER: MISSING: ZZZZ is not in the sector map")
    block = ticker_now.driver_block(Ctx(), "ZZZZ", None, {}, "spdr-sector-map.json does not exist", NOW)
    assert "sector map: spdr-sector-map.json does not exist" in block["line"]


def test_levels_have_distance_from_the_live_price(monkeypatch, tmp_path):
    tech = {"basisDate": "2026-11-20", "levels": {"support": [{"price": 95.0, "date": "2026-10-01", "touches": 2}],
                                                  "resistance": [{"price": 110.0, "date": "2026-09-01", "touches": 1}]},
            "sma": {"20": 102.0, "50": 100.0, "200": 90.0}, "rsi14": 55.0, "atr14": 2.0, "atrPct": 2.0, "trend": {"label": "up"}}
    monkeypatch.setattr(ticker_now.techcalc, "compute", lambda loaded: (tech, []))
    block = ticker_now.levels_block("AAA", 100.0, object(), tmp_path, NOW)
    by_kind = {lv["kind"]: lv for lv in block["levels"]}
    assert by_kind["support"]["distancePct"] == -5.0 and by_kind["resistance"]["distancePct"] == 10.0
    assert block["nearestBelow"]["price"] == 95.0 and block["nearestAbove"]["price"] == 110.0
    assert block["averages"]["sma200"]["distancePct"] == 11.11 and block["watchLevels"] is None
    assert ticker_now.levels_block("AAA", None, object(), tmp_path, NOW)["status"] == "MISSING"


def test_watch_levels_file_adds_cut_and_target_distance(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "watch_levels.json").write_text(json.dumps({"v": 1, "asOf": "2026-11-23T08:00:00-06:00", "symbols": {
        "AAA": {"cut": 90.0, "target": 120.0, "trend": "up"}}}), encoding="utf-8")
    got = ticker_now._watch_levels(tmp_path, "AAA", 100.0)
    assert got["cutDistancePct"] == -10.0 and got["targetDistancePct"] == 20.0
    assert ticker_now._watch_levels(tmp_path, "BBB", 100.0) is None


def test_report_date_ignores_a_past_etrade_date_and_shows_a_disagreement(monkeypatch):
    def next_report(ctx, symbol, today):
        return SimpleNamespace(error=None, part={"source": "nasdaq_earnings_date", "asOf": "2026-11-23T10:00:00-05:00", "date": "2027-01-12",
                                                 "time": "time-after-hours", "estimated": False, "epsEstimate": 1.0, "note": None})
    monkeypatch.setattr(ticker_now.cardparts, "next_report", next_report)
    past = dict(row("NVDA", 100, 99, 1.0), nextEarningDate="11/17/2026")
    got = ticker_now.report_block(Ctx(), past, NOW, "NVDA")
    assert got["date"] == "2027-01-12" and got["time"] == "after close (AMC)" and "in the past" in " ".join(got["sourceGaps"])
    later = dict(row("JPM", 100, 99, 1.0), nextEarningDate="01/14/2027")
    got = ticker_now.report_block(Ctx(), later, NOW, "JPM")
    assert got["disagree"] is True and "2027-01-12 vs 2027-01-14" in got["note"]


def test_position_is_read_from_the_state_file_with_its_age(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "portfolio_state.json").write_text(json.dumps({
        "asOf": "2026-11-23T08:00:00-06:00", "accountId": "****1744",
        "stock": {"positions": [{"symbol": "GME", "quantity": 20.0, "marketValue": 546.0}]},
        "options": {"positions": [{"symbol": "GME 261218C00030000", "underlying": "GME", "quantity": 4.0, "marketValue": 584.0}]}}), encoding="utf-8")
    got = ticker_now.position_block(tmp_path, "GME", row("GME", 30.0, 29.0, 3.4), NOW)
    assert got["held"] and got["shares"]["marketValueAtLivePrice"] == 600.0 and got["options"][0]["quantity"] == 4.0
    assert got["ageSec"] == 3600 and got["stale"] is True
    assert ticker_now.position_block(tmp_path, "XOM", None, NOW)["held"] is False
    assert ticker_now.position_block(tmp_path / "none", "XOM", None, NOW)["status"] == "MISSING"


def test_ticker_now_run_prints_the_crude_line_for_xom(monkeypatch, tmp_path):
    rows = {"XOM": row("XOM", 156.9, 160.0, -1.9), "USO": row("USO", 66.0, 69.0, -4.4), "XLE": row("XLE", 90.0, 91.0, -1.0),
            "CL=F": dict(row("CL=F", 79.6, 80.2, -0.7), source=drv.YAHOO)}
    monkeypatch.setattr(ticker_now.drv, "live_quotes", lambda ctx, e, y, now: ({k: v for k, v in rows.items() if k in e + y}, {}, []))
    monkeypatch.setattr(ticker_now.drv, "load_sector_map", lambda ws: (SECTOR_MAP, None))
    bars = [{"date": f"2026-10-{d:02d}", "close": 150.0, "volume": 2_000_000, "high": 151.0, "low": 149.0} for d in range(1, 29) if datetime(2026, 10, d).weekday() < 5]
    monkeypatch.setattr(ticker_now.bardata, "load", lambda ctx, s: SimpleNamespace(rows=bars, source="yahoo_chart"))
    monkeypatch.setattr(ticker_now.techcalc, "compute", lambda loaded: ({"basisDate": "2026-10-28", "levels": {"support": [], "resistance": []},
                                                                         "sma": {}, "rsi14": 50, "atr14": 1, "atrPct": 1, "trend": {"label": "flat"}}, []))
    monkeypatch.setattr(ticker_now.company_news, "run", lambda a, ctx: Result({"rows": [{"published_at": "2026-11-23T08:00:00-06:00", "title": "XOM news",
                                                                                         "source": "yahoo_rss"}], "sources": [{"source": "yahoo_rss", "ok": True, "fetchedAt": "2026-11-23T08:59:00-06:00"}]}))
    monkeypatch.setattr(ticker_now.cardparts, "next_report", lambda ctx, s, t: SimpleNamespace(error=None, part={
        "source": "nasdaq_earnings_date", "asOf": "2026-11-23T10:00:00-05:00", "date": None, "time": None, "note": "none"}))
    ns = SimpleNamespace(symbol="XOM", options=False, expiries=2, max_dte=None, workspace=str(tmp_path))
    result = ticker_now.run(ns, Ctx())
    assert result.data["driverLine"].startswith("DRIVER (oil): crude oil (USO) 66.00")
    assert any(line.startswith("DRIVER (oil)") for line in result.data["text"])
    names = {b["name"]: b for b in result.data["blocks"]}
    assert all(b["source"] and b["asOf"] for b in names.values() if b["status"] == "ok")
    assert names["position"]["status"] == "MISSING"  # no state file in the temp workspace: a MISSING line, not a guess
    assert any(line.startswith("MISSING: POSITION") for line in result.data["text"])


# ---------- MCP tools ----------

def test_mcp_has_both_tools_read_only_and_ticker_now_checks_its_input(monkeypatch):
    assert {"market_now", "ticker_now"} <= set(tools.TOOLS) and len(tools.TOOLS) <= tools.MAX_TOOLS
    seen = []
    monkeypatch.setattr(tools, "_woden_data", lambda *a, **k: seen.append((a, k)) or "{}")
    assert tools.call("market_now", {})[1] is False
    assert tools.call("ticker_now", {"symbol": "xom", "options": True, "expiries": 3})[1] is False
    assert seen[0][0] == ("market-now",) and seen[0][1]["ok_codes"] == (0, 10)  # exit 10 keeps the rows that worked
    assert seen[1][0] == ("ticker-now", "XOM", "--options", "--expiries", "3")
    for bad in ({"symbol": "-h"}, {"symbol": "XOM", "options": "yes"}, {"symbol": "XOM", "options": True, "expiries": 99}, {}):
        assert tools.call("ticker_now", bad)[1] is True
    assert tools.call("market_now", {"refresh_breadth": 600})[1] is True  # the sweep flag is not reachable from the tool


def test_yahoo_row_recomputes_the_percent_from_price_and_prior_close():
    raw = {"symbol": "^VIX", "regularMarketPrice": 26.62, "regularMarketPreviousClose": 35.89, "regularMarketChangePercent": -57.41,
           "regularMarketTime": STAMP, "marketState": "POSTPOST"}
    got = drv.yahoo_row(raw, NOW)
    assert got["changePct"] == -25.83 and got["source"] == drv.YAHOO


# ---------- fix 11/24: pre-market live data ----------

PRE = datetime(2026, 11, 24, 13, 52, tzinfo=timezone.utc)  # Tuesday 08:52 ET, 07:52 CT, pre-market
MON_CLOSE = int(datetime(2026, 11, 23, 21, 0, tzinfo=timezone.utc).timestamp())


def test_premarket_row_uses_the_extended_price_vs_the_last_regular_close():
    ext = {"lastPrice": 713.76, "percentChange": -1.18, "timeOfLastTrade": int(PRE.timestamp()) - 5, "quoteStatus": "EH_REALTIME"}
    r = drv.etrade_row(item("SPY", 722.29, 722.29, 0.0, ts=MON_CLOSE, ext=ext), PRE)
    assert r["price"] == 713.76 and r["previousClose"] == 722.29 and r["changePct"] == -1.18
    assert r["priceBasis"] == "extended" and r["asOf"].startswith("2026-11-24T07:51") and not r["stale"]
    line = market_now.today_line(r)
    assert line.startswith("SPY DOWN 1.2% vs Monday 11/23 close (pre-market 713.76")


def test_regular_session_row_is_unchanged_by_the_premarket_rule():
    r = row("SPY", 722.29, 689.81, 4.71)
    assert r["price"] == 722.29 and r["changePct"] == 4.71 and "priceBasis" not in r


def test_stale_etrade_index_row_is_replaced_by_a_newer_yahoo_row(monkeypatch):
    old = int(datetime(2026, 11, 23, 5, 1, tzinfo=timezone.utc).timestamp())
    e = {"VIX9D": drv.etrade_row(item("VIX9D", 27.76, 27.76, 0.0, kind="INDX", ts=old), PRE),
         "VIX": drv.etrade_row(item("VIX", 29.49, 26.62, 10.78, kind="INDX", ts=int(PRE.timestamp())), PRE)}
    assert e["VIX9D"]["stale"] and not e["VIX"]["stale"]
    y = dict(e["VIX9D"], source=drv.YAHOO, asOf="2026-11-23T15:15:01-06:00", stale=False, changePct=-31.83, symbol="^VIX9D")
    asked = []
    monkeypatch.setattr(drv, "etrade_quotes", lambda s, now, sec: (dict(e), None))
    monkeypatch.setattr(drv, "yahoo_quotes", lambda ctx, s, now: (asked.extend(s) or {"^VIX9D": y}, None))
    rows, notes, _ = drv.live_quotes(Ctx(), ["VIX9D", "VIX"], [], PRE)
    assert asked == ["^VIX9D"]
    assert rows["VIX9D"]["source"] == drv.YAHOO and rows["VIX9D"]["etradeAsOf"].startswith("2026-11-22T23:01")
    assert rows["VIX9D"]["changePct"] is None and rows["VIX9D"]["priceBasis"] == "prior session close"
    assert rows["VIX"]["source"] == drv.ETRADE and notes["yahooNewerFor"] == ["VIX9D"] and notes["yahooBackupFor"] == []
