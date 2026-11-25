"""Item M3 (11/25): the 12:00 message of 11/24 showed "equal-weight S&P (RSP) $92.18 -8.7%".

Root cause: the live fix at send read the "P" of "S&P" as the ticker P (Everpure) and wrote P's price over RSP's.
Offline. The fixture rows are the real 11/24 rows: P from `woden-etrade quotes P`, its 12:00 price and move from
`workspace/governance/livefix-log.jsonl`; RSP and SPY 12:00 values from the sent message `v2-1200.txt`.
"""

import datetime as dt
from types import SimpleNamespace

from woden_data import drivers as drv
from woden_data import livefix as lf
from woden_data import quotecheck
from woden_data.commands import bottom_pack, evening_scan, market_now
from woden_data.core import Result
from woden_data.read import collect
from woden_data.watch import feed, schedule, sweep
from woden_data.watch.feed import Feed

NOW = dt.datetime(2026, 11, 24, 12, 2, tzinfo=schedule.CT)
STAMP = int(NOW.timestamp()) - 5

# the line of v2-1200.txt, as written by Woden (correct)
LINE_1200 = ("**🕛 Midday · 12:00 PM CT**\n**SPY is down 0.4% vs Monday's close.**\n\n**Market since 7:00**\n"
             "• SPY $719.46 · **-0.4%**, QQQ $639.76 · **-1.7%**, chips (SMH) $428.66 · **-6.9%**; equal-weight S&P (RSP) "
             "$214.41 · **+0.8%**, small caps (IWM) $267.85 · **+0.8%**")


def item(symbol, last, prev, pct, ts=STAMP):
    return {"symbol": symbol, "quoteStatus": "REALTIME", "dateTimeUTC": ts, "Product": {"symbol": symbol, "securityType": "EQ"},
            "All": {"lastTrade": last, "previousClose": prev, "changeClosePercentage": pct, "timeOfLastTrade": ts}}


SPY = item("SPY", 719.46, 722.29, -0.39)
RSP = item("RSP", 214.41, 212.82, 0.75)
P = item("P", 92.18, 101.01, -8.74)  # EVERPURE INC CL A: the raw row that gave 92.18
BAD_RSP = dict(P, symbol="RSP")  # the same row served as RSP
OTHERS = {"QQQ": item("QQQ", 639.76, 650.84, -1.7), "SMH": item("SMH", 428.66, 460.43, -6.9),
          "IWM": item("IWM", 267.85, 265.72, 0.8)}


def parsed(*items):
    return {i["symbol"]: lf.parse_quote(i) for i in items}


# --- the root: the live fix at send --------------------------------------------------------------------------------

def test_s_and_p_in_a_company_name_is_not_the_ticker_p():
    res = lf.fix_text(LINE_1200, quotes=parsed(SPY, RSP, P, *OTHERS.values()), now=NOW)
    assert "$92.18" not in res.text and "-8.7%" not in res.text
    assert res.text == LINE_1200 and res.checked == 5  # SPY QQQ SMH RSP IWM, all fresh
    assert "P" not in res.symbols and "RSP" in res.symbols


def test_the_bad_row_as_rsp_is_rejected_and_the_written_number_stays():
    res = lf.fix_text(LINE_1200, quotes=parsed(SPY, BAD_RSP, *OTHERS.values()), now=NOW)
    assert "$92.18" not in res.text and "(RSP) $214.41 · **+0.8%**" in res.text
    assert "RSP" in res.missing and res.rejected["RSP"].startswith("bad quote: move -8.7% is 8.3 points from SPY -0.4%")
    assert "RSP not used" in res.summary()


def test_company_ticker_forms_are_read_and_strikes_and_targets_are_not():
    text = ("t\nMKS (MKSI) $191.32 · **-6.8%**; NVDA (Nvidia) $156.78; futures: S&P **-0.3%**\n"
            "• GameStop (GME) $30 calls x4; GameStop (GME) $33 target; Nasdaq 100 (QQQ) $638.10")
    got = [(c.sym, c.price and c.price[2]) for c in lf.find_claims(text)]
    assert got == [("MKSI", 191.32), ("NVDA", 156.78), ("QQQ", 638.10)]


def test_a_live_price_far_from_the_written_price_is_not_used_for_any_symbol():
    res = lf.fix_text("t\nAcme (ACME) $214.41 · **+0.8%**", quotes=parsed(SPY, dict(P, symbol="ACME")), now=NOW)
    assert not res.changed and "57% from the written $214.41" in res.rejected["ACME"]
    res = lf.fix_text("t\nAcme (ACME) **-0.3%**", quotes=parsed(SPY, dict(P, symbol="ACME")), now=NOW)
    assert not res.changed and "8.4 points from the written -0.3%" in res.rejected["ACME"]


def test_after_the_close_a_close_number_is_not_replaced_by_the_after_hours_price():
    close = int(dt.datetime(2026, 11, 24, 15, 0, tzinfo=schedule.CT).timestamp())
    spy = item("SPY", 718.78, 722.29, -0.49, ts=close)
    spy["quoteStatus"] = "EH_OPEN"
    spy["All"]["ExtendedHourQuoteDetail"] = {"lastPrice": 712.0, "percentChange": -1.42, "quoteStatus": "EH_OPEN",
                                             "timeOfLastTrade": close + 3 * 3600}
    text = "t\nSPDR S&P 500 (SPY) $718.78 · **-0.5%**"
    res = lf.fix_text(text, quotes=parsed(spy), now=NOW)
    assert res.text == text and res.fresh == 1


def test_the_overnight_row_with_no_day_move_is_not_written_over_the_message():
    # real rows of 11/25 01:33 CT: the 11/23 close, 0.0%, stamped 11/24 15:00
    rolled = [item(s, p, p, 0.0) for s, p in (("SPY", 722.29), ("RSP", 212.82), ("QQQ", 651.03), ("SMH", 460.18), ("IWM", 265.74))]
    res = lf.fix_text(LINE_1200, quotes=parsed(*rolled), now=NOW)
    assert res.text == LINE_1200 and "no day move" in res.rejected["RSP"] and len(res.rejected) == 5


def test_one_unknown_symbol_does_not_drop_the_whole_pull(monkeypatch):
    import json
    reply = {"ok": False, "error": "partial_data", "data": {"quotes": [SPY]}, "missing": ["MKS"]}
    monkeypatch.delenv("WODEN_LIVEFIX_QUOTES_FILE", raising=False)
    monkeypatch.setattr(lf.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(reply).encode()))
    got, note = lf.fetch_quotes(["MKS", "SPY"])
    assert note == "" and got["SPY"]["price"] == 719.46


# --- the shared sanity check ---------------------------------------------------------------------------------------

def view(price, prev, basis="regular", day="2026-11-24"):
    return {"price": price, "prev": prev, "basis": basis, "day": day}


def test_the_real_chip_selloff_day_passes_and_the_bad_rows_do_not():
    day = {"SPY": view(718.78, 722.29), "SMH": view(426.75, 460.43), "XLV": view(103.0, 100.0), "XLK": view(96.7, 100.0),
           "RSP": view(213.96, 212.82), "ANT": view(50.0, 100.0)}  # SMH -7.3%, 6.8 points from SPY: real. ANT: a stock
    assert quotecheck.screen(day) == {}
    assert "from SPY" in quotecheck.screen({**day, "RSP": view(92.18, 101.01)})["RSP"]
    assert "stored close 212.82" in quotecheck.screen({"RSP": view(92.18, 92.5)}, {"RSP": 212.82})["RSP"]
    # no trade yet pre-market, or a quote of another day: its move is not compared with SPY's
    assert quotecheck.screen({"SPY": view(660, 722, "extended"), "XLP": view(80, 80, "idle")}) == {}
    assert quotecheck.screen({"SPY": view(660, 722), "XLP": view(80, 80, day="2026-11-23")}) == {}


def test_a_closed_market_feed_where_no_fund_moved_is_rolled_over_and_all_of_it_is_missing(monkeypatch):
    real = (("SPY", 722.29), ("RSP", 212.82), ("SMH", 460.18))  # real rows 11/25 01:33 CT
    flat = {s: view(p, p, "closed") for s, p in real}
    assert set(quotecheck.screen(flat)) == {"SPY", "RSP", "SMH"}
    assert quotecheck.screen({**flat, "QQQ": view(652.0, 651.03, "closed")}) == {}  # one fund moved: the feed is live
    assert quotecheck.screen({s: view(p, p) for s, p in real}) == {}  # in a session a flat fund is not judged
    night = dt.datetime(2026, 11, 25, 1, 40, tzinfo=schedule.CT)
    ts = int(dt.datetime(2026, 11, 24, 15, 0, tzinfo=schedule.CT).timestamp())
    monkeypatch.setattr(drv, "etrade_quotes",
                        lambda s, now, sec: ({n: drv.etrade_row(item(n, p, p, 0.0, ts), now) for n, p in real}, None))
    monkeypatch.setattr(drv, "yahoo_quotes", lambda ctx, s, now: ({}, None))
    ctx = SimpleNamespace(cache=None, deadline=SimpleNamespace(remaining=lambda: 30.0))
    rows, notes, _ = drv.live_quotes(ctx, [s for s, _p in real], [], night)
    assert rows == {} and "rolled-over feed" in notes["rejected"]["SPY"]


def test_reference_close_is_the_last_one_before_the_day_and_not_an_old_one():
    bars = [{"date": "2026-11-23", "close": 212.82}, {"date": "2026-11-24", "close": 213.96}]
    assert quotecheck.ref_close(bars, "2026-11-24") == 212.82
    assert quotecheck.ref_close(bars, "2026-12-24") is None


# --- every consumer ------------------------------------------------------------------------------------------------

def _gone_blocks(indexes):
    gone = {n: {"status": "MISSING", "reason": "not in this test"} for n in
            ("sectors", "breadth", "risk", "drivers", "news", "calendar")}
    return {"indexes": indexes, **gone}


def test_market_now_shows_rsp_missing_with_the_reason_not_minus_8_7(monkeypatch):
    rows = {i["symbol"]: drv.etrade_row(i, NOW) for i in (SPY, BAD_RSP, *OTHERS.values())}
    monkeypatch.setattr(drv, "etrade_quotes", lambda s, n, sec: (dict(rows), None))
    monkeypatch.setattr(drv, "yahoo_quotes", lambda ctx, s, now: ({}, None))
    ctx = SimpleNamespace(cache=None, deadline=SimpleNamespace(remaining=lambda: 30.0))
    quotes, notes, problems = drv.live_quotes(ctx, ["SPY", "RSP", "QQQ", "SMH", "IWM"], [], NOW)
    assert "RSP" not in quotes and set(notes["rejected"]) == {"RSP"} and any("RSP not used" in p for p in problems)
    blocks = _gone_blocks(market_now.indexes_block(quotes, NOW))
    text = "\n".join(market_now.render(blocks, "line", NOW, "regular", notes["rejected"]))
    assert "MISSING: RSP: bad quote: move -8.7%" in text and "RSP 92.18" not in text
    assert "SMH 428.66 -6.90%" in text  # the real chip selloff stays


def test_one_fund_alone_is_still_judged_against_spy_and_spy_is_not_returned(monkeypatch):
    asked = []

    def pull(symbols, now, seconds):
        asked.extend(symbols)
        return {i["symbol"]: drv.etrade_row(i, now) for i in (SPY, BAD_RSP)}, None
    monkeypatch.setattr(drv, "etrade_quotes", pull)
    ctx = SimpleNamespace(cache=None, deadline=SimpleNamespace(remaining=lambda: 30.0))
    rows, notes, _ = drv.live_quotes(ctx, ["RSP"], [], NOW)
    assert asked == ["RSP", "SPY"] and rows == {} and "RSP" in notes["rejected"]


def test_bottom_pack_drops_the_bad_yahoo_row():
    def yrow(sym, price, prev):
        return {"symbol": sym, "price": price, "previousClose": prev, "priceTime": NOW.isoformat()}
    ctx = SimpleNamespace(cache=SimpleNamespace(load_bars=lambda s: None))
    got = bottom_pack.screen_quotes(ctx, {"SPY": yrow("SPY", 719.46, 722.29), "RSP": yrow("RSP", 92.18, 101.01)})
    assert list(got) == ["RSP"]


def test_evening_scan_drops_a_gauge_whose_bar_is_bad():
    def series(prev, last):
        return SimpleNamespace(index={"2026-11-23": 0, "2026-11-24": 1}, c=[prev, last])
    got = evening_scan._bad_gauges({"SPY": series(722.29, 718.78), "RSP": series(101.01, 92.2), "SMH": series(460.43, 426.75)},
                                   ["SPY", "RSP", "SMH"], "2026-11-24")
    assert list(got) == ["RSP"]


def test_market_read_inputs_name_the_bad_quote_as_missing(monkeypatch):
    from woden_data.commands import quote

    rows = [{"symbol": s, "price": p, "previousClose": c, "priceTime": NOW.isoformat()}
            for s, p, c in (("SPY", 719.46, 722.29), ("RSP", 92.18, 101.01))]
    monkeypatch.setattr(quote, "run", lambda args, ctx: Result({"rows": rows}))
    missing: list = []
    got = collect._quotes(None, ["SPY", "RSP"], [], missing)
    assert list(got) == ["SPY"] and missing[0]["item"] == "quote RSP" and "bad quote" in missing[0]["reason"]


def test_sweep_stores_the_bad_quote_as_a_missing_row(tmp_path, monkeypatch):
    monkeypatch.setenv("WODEN_WATCH_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("WODEN_WATCH_DB", str(tmp_path / "watch.sqlite"))
    monkeypatch.setenv("WODEN_WATCH_WATCHLIST", str(tmp_path / "watchlist.txt"))
    (tmp_path / "watchlist.txt").write_text("AAA\n")
    at = dt.datetime(2026, 11, 24, 12, 0, tzinfo=schedule.CT)
    ts = int(at.timestamp()) - 5

    def fetch(symbols, seconds=8.0):
        return Feed(items={"SPY": item("SPY", 719.46, 722.29, -0.39, ts), "RSP": dict(item("P", 92.18, 101.01, -8.74, ts), symbol="RSP")})
    out = sweep.run_sweep(now=at.astimezone(dt.timezone.utc), slot="12:00", fetch_fn=fetch, waker=lambda *a: None)
    assert "RSP" in out["missingSymbols"] and "SPY" not in out["missingSymbols"]
    assert any("quote of RSP not used: bad quote" in w for w in out["warnings"])
    assert feed.rejected({"AAA": {"last": 10.0, "prev_close": 100.0, "session": "regular"}}) == {}  # no limit for stocks
