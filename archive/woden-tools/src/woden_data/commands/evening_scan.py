"""`evening-scan`: the evening scan of v2 (design 2.5 to 2.8). One run per market day, about 17:00 CT.

Steps: universe (core + watchlist + held + reporters + movers) -> fresh daily bars -> the 14 setup rules ->
2-year line per price-only setup -> rank score -> earnings block with implied move -> hot list.
The output holds the watchlist and the wider market, both. Read-only: it trades nothing and sends no message.

State written (unless --no-write): `<workspace>/state/watch_hot.json` (hot list), `<workspace>/state/evening_scan.json`
(the full result), `setups.sqlite` next to the bars store (core universe, sector map, 2-year lines, flags, hot list).
"""

import argparse
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import clock, etrade_bridge, output, quotecheck
from ..core import Context, Result
from ..errors import DataError, UsageError
from ..pctfmt import pct_text
from ..setups import earn, history, loader, rank, rules, store as sstore, universe as uni
from ..setups.market import SECTOR_FUNDS, Market
from ..setups.series import Series
from . import universe as optionable_cmd

NAME = "evening-scan"
HELP = "Evening scan: 14 setup rules on the universe, rank, 2-year line, earnings block with implied move, hot list."
DEFAULT_TIMEOUT = 1500.0

DEFAULT_WORKSPACE = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace"
GAUGES = ["SPY", "QQQ", "IWM", "DIA", "RSP", "SMH", "USO", "GLD", "UUP", "KRE"]
CORE_TTL_NOTE = "rebuilt each Sunday"
HISTORY_TTL_DAYS = 7
EARN_SESSIONS = 12  # the block shows 10; A6 reads 5 to 12
BLOCK_SESSIONS = 10
SIGNAL_SECONDS_RESERVE = 25.0


def add_arguments(parser) -> None:
    parser.add_argument("--workspace", metavar="DIR", default=DEFAULT_WORKSPACE, help="the Woden workspace folder (default: the live one)")
    parser.add_argument("--ask", action="append", default=[], metavar="SYM", help="a name he asked for: goes first in the rank (repeatable)")
    parser.add_argument("--news-tag", action="append", default=[], metavar="SYM:up|down", help="a material news tag for rule A8 (repeatable)")
    parser.add_argument("--top", type=int, default=40, help="wider-market flags in the printed result (default 40; the file holds all)")
    parser.add_argument("--rebuild-universe", action="store_true", help="rebuild the core universe now (default: each Sunday)")
    parser.add_argument("--recompute-history", action="store_true", help="recompute the 2-year lines now (default: weekly)")
    parser.add_argument("--no-refresh", action="store_true", help="do not fetch fresh daily bars: use the stored bars as they are")
    parser.add_argument("--no-etrade", action="store_true", help="skip E*TRADE (implied move, next earnings date)")
    parser.add_argument("--no-write", action="store_true", help="write no state file and no SQLite row (a dry run)")
    parser.add_argument("--setups-db", metavar="PATH", default=None, help="the SQLite file of this command (default: next to the bars store)")


def _write_json(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _last_sunday(day: date) -> date:
    return day - timedelta(days=(day.weekday() + 1) % 7)


def _parse_news(items: list[str]) -> dict[str, str]:
    out = {}
    for item in items:
        sym, _, side = item.partition(":")
        if side.lower() not in ("up", "down") or not sym.strip():
            raise UsageError("--news-tag takes SYM:up or SYM:down")
        out[sym.strip().upper()] = side.lower()
    return out


def _round(v, n=4):
    return None if v is None else round(v, n)


def _bad_gauges(all_series: dict, gauges: list[str], target: str) -> dict[str, str]:
    """{gauge: reason} for the funds whose bar of `target` fails the shared sanity check (`quotecheck`)."""
    views = {}
    for sym in gauges:
        s = all_series.get(sym)
        i = s.index.get(target) if s else None
        if i:
            views[sym] = {"price": s.c[i], "prev": s.c[i - 1], "day": target, "basis": "regular"}
    return quotecheck.screen(views)


def _name_row(sym, s: Series, i, m: Market, flags_here, cal_row, group, fund, source_note="bars") -> dict:
    c = s.c[i]
    pct = m.rs_pct(s.dates[i], m.rs_of(sym, i))
    return {
        "symbol": sym, "group": group, "status": "scanned", "asOf": s.dates[i], "source": source_note,
        "close": _round(c), "dayMovePct": _round((c / s.c[i - 1] - 1) * 100, 2) if i else "MISSING",
        "dayMoveText": pct_text((c / s.c[i - 1] - 1) * 100) if i else "MISSING",
        "rsi14": _round(s.rsi[i], 1) if s.rsi[i] is not None else "MISSING",
        "stretch": _round(s.stretch[i], 2) if s.stretch[i] is not None else "MISSING",
        "aboveSma50": (c > s.sma50[i]) if s.sma50[i] is not None else "MISSING",
        "aboveSma200": (c > s.sma200[i]) if s.sma200[i] is not None else "MISSING",
        "rs63Pct": _round(pct, 3) if pct is not None else "MISSING", "sectorFund": fund or "MISSING",
        "setups": sorted({f["setup"] + ("/" + f["side"]) for f in flags_here}),
        "reports": None if cal_row is None else {"date": cal_row["date"], "time": cal_row["time"]},
    }


def run(args, ctx: Context) -> Result:
    t0 = clock.monotonic()
    now = ctx.now()
    warnings: list[str] = []
    ws = Path(args.workspace)
    asked = [a.upper() for a in args.ask]
    news = _parse_news(args.news_tag)
    target = loader.target_session(now)
    target_d = date.fromisoformat(target)
    run_ct = output.iso_ct(now)

    watch_all = uni.read_symbols_file(ws / "watchlist.txt")
    if not watch_all:
        warnings.append(f"no watchlist read from {ws / 'watchlist.txt'}")
    held = uni.held_names(ws / "state" / "portfolio_state.json")
    sector_cache = uni.read_sector_cache(ws / "state" / "sector_cache.json")
    dividends = {}
    try:
        dividends = json.loads((ws / "state" / "dividends.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass

    st = None if args.no_write else sstore.Store(args.setups_db)
    mem_store = st or sstore.Store(":memory:")
    try:
        return _run(args, ctx, t0, now, warnings, ws, asked, news, target, target_d, run_ct, watch_all, held, sector_cache, dividends, mem_store)
    finally:
        mem_store.close()


def _run(args, ctx, t0, now, warnings, ws, asked, news, target, target_d, run_ct, watch_all, held, sector_cache, dividends, store) -> Result:
    timings: dict[str, float] = {}

    def mark(name, since):
        timings[name] = round(clock.monotonic() - since, 1)

    # ---- 1. universe -----------------------------------------------------
    t = clock.monotonic()
    optionable: set[str] = set()
    try:
        listed = optionable_cmd.get(ctx, stale_ok=True)
        optionable = set(listed.symbols)
        warnings += listed.warnings
    except DataError as error:
        warnings.append(f"optionable list unavailable ({error.reason}): the core universe uses the stored core if any")
    conn = loader.connect_ro()
    since = (target_d - timedelta(days=45)).isoformat()
    liq = uni.liquidity(conn, since)
    types = uni.instrument_types(conn)
    cached = store.kv_get("core")
    rebuild = args.rebuild_universe or cached is None or cached[0].date() < _last_sunday(now.astimezone(output.CT).date())
    if rebuild and optionable:
        core = uni.build_core(liq, types, optionable, target)
        core["builtAt"] = run_ct
        store.kv_put("core", core, now)
        core_note = "rebuilt"
    elif cached is not None:
        core, core_note = cached[1], "stored"
        core["builtAt"] = core.get("builtAt") or cached[0].isoformat(timespec="seconds")
    else:
        conn.close()
        raise DataError("no optionable list and no stored core universe: cannot build the universe")
    mark("universe", t)

    # ---- 2. earnings calendar -------------------------------------------
    t = clock.monotonic()
    start = target_d + timedelta(days=1)
    cal_rows, cal_warn, cal_failed = earn.calendar(ctx, start, EARN_SESSIONS)
    warnings += cal_warn
    recent = earn.recent_reports(ctx, target_d, 3)
    mark("earnings calendar", t)

    liquid_reporters = []
    for sym, row in cal_rows.items():
        sess = earn.sessions_between(target_d, date.fromisoformat(row["date"]))
        if sess <= BLOCK_SESSIONS and sym in liq and liq[sym]["dollarVolume"] >= uni.MIN_DOLLAR_VOLUME and liq[sym]["close"] >= uni.MIN_PRICE \
                and types.get(sym) == "EQUITY":
            liquid_reporters.append(sym)
    movers = uni.find_movers(conn, [s for s in liq if liq[s]["dollarVolume"] >= uni.MIN_DOLLAR_VOLUME and types.get(s) == "EQUITY"], target)
    mover_syms = sorted({x["symbol"] for x in movers})
    reasons = uni.compose(core["members"], watch_all, held, sorted(liquid_reporters), mover_syms)
    members = list(reasons)
    gauges = [g for g in dict.fromkeys(GAUGES + SECTOR_FUNDS)]
    conn.close()

    # ---- 3. fresh bars ---------------------------------------------------
    t = clock.monotonic()
    refresh_info = {"skipped": True}
    if not args.no_refresh:
        reserve = max(SIGNAL_SECONDS_RESERVE, 0.45 * ctx.deadline.remaining())
        refresh_info = loader.refresh(ctx, list(dict.fromkeys(gauges + members)), target, reserve=reserve)
        if refresh_info.get("stopped"):
            warnings.append(f"bar refresh stopped early ({refresh_info['stopped']}): {refresh_info['notRun']} stale name(s) not refreshed")
    mark("bar refresh", t)

    # ---- 4. series and market -------------------------------------------
    t = clock.monotonic()
    conn = loader.connect_ro()
    types = uni.instrument_types(conn)
    first = (target_d - timedelta(days=800)).isoformat()
    all_series = loader.load_series(conn, list(dict.fromkeys(members + gauges)), adjusted=False, first_date=first)
    bar_rows = sum(s.n for s in all_series.values())
    spy = all_series.get("SPY")
    if spy is None or target not in spy.index:
        conn.close()
        raise DataError(f"SPY has no bar for {target}: the scan needs it (market state, RS63)")
    rejected = _bad_gauges(all_series, gauges, target)
    for sym, why in rejected.items():  # a bad gauge is MISSING with the reason; no rank or flag reads it
        del all_series[sym]
        warnings.append(f"gauge {sym} not used: {why}")
    funds = {f: all_series[f] for f in gauges if f in all_series}
    stock_syms = [s for s in members if s in all_series and types.get(s, "EQUITY") == "EQUITY"]
    fresh = [s for s in stock_syms if all_series[s].dates[-1] == target]
    not_scanned = [
        {"symbol": s, "group": reasons[s][0], "reason": ("no stored bars (or fewer than 60)" if s not in all_series else
                                                          f"last bar {all_series[s].dates[-1]} is older than {target}")}
        for s in members if s not in fresh and (s not in all_series or types.get(s, "EQUITY") == "EQUITY")
    ]
    gauge_members = [s for s in members if s in all_series and types.get(s, "EQUITY") != "EQUITY"]
    uni_series = {s: all_series[s] for s in fresh}
    m = Market(uni_series, spy, funds)
    mark("series+market", t)

    # sector map
    sec_cached = store.kv_get("sectors")
    sectors: dict[str, dict] = {}
    if sec_cached is not None and (now - sec_cached[0]).days < 7 and all(s in sec_cached[1] for s in fresh):
        sectors = sec_cached[1]
    else:
        sectors = uni.sector_map(uni_series, funds, spy, sector_cache)
        store.kv_put("sectors", sectors, now)
    sector_of = {s: (sectors.get(s) or {}).get("fund") for s in fresh}

    # ---- 5. flags --------------------------------------------------------
    t = clock.monotonic()
    watch_held = set(watch_all) | set(held)
    earn_sessions = {
        sym: earn.sessions_between(target_d, date.fromisoformat(r["date"])) for sym, r in cal_rows.items()
    }

    def extras_for(sym, s) -> rules.Extras:
        x = rules.Extras(sector_fund=sector_of.get(sym), earn_sessions=earn_sessions.get(sym), news_dir=news.get(sym), dividend=dividends.get(sym))
        r = recent.get(sym)
        if r:
            x.reaction_day1 = earn.day1_date(r["date"], r["time"], s.dates)
        return x

    flags: list[dict] = []
    flags_by_name: dict[str, list[dict]] = {}
    for sym in fresh:
        if types.get(sym, "EQUITY") != "EQUITY":
            continue
        s = uni_series[sym]
        found = rules.evaluate(s, s.n - 1, m, extras_for(sym, s))
        if found:
            flags_by_name[sym] = found
            flags += found
    mark("rules", t)

    # ---- 6. second pass: A5 past moves, A6 IV/RV (E*TRADE), earnings block ----
    t = clock.monotonic()
    use_etrade = not args.no_etrade and etrade_bridge.token_state() == etrade_bridge.ACTIVE
    if not args.no_etrade and not use_etrade:
        warnings.append("E*TRADE token is not ACTIVE: no implied move, no next-earnings-date check (this tool never logs in)")
    exe = earn.etrade_exe() if use_etrade else None
    straddle_budget = earn.MAX_STRADDLES
    straddles: dict[str, dict] = {}
    pasts: dict[str, dict] = {}

    def get_past(sym):
        if sym not in pasts and ctx.deadline.remaining() > earn.BUDGET_MIN:
            pasts[sym] = earn.past_moves(ctx, uni_series[sym], sym)
        return pasts.get(sym)

    def get_straddle(sym):
        nonlocal straddle_budget
        if sym in straddles:
            return straddles[sym]
        row = cal_rows.get(sym)
        if not use_etrade or not exe or row is None or straddle_budget <= 0 or ctx.deadline.remaining() < earn.BUDGET_MIN + earn.STRADDLE_SECONDS:
            return None
        straddle_budget -= 1
        straddles[sym] = earn.straddle(sym, row["date"], row["time"], exe)
        return straddles[sym]

    block_syms = [s for s in cal_rows if s in watch_held and earn_sessions[s] <= BLOCK_SESSIONS and s in all_series]
    extra_block: list[str] = []
    for sym, found in list(flags_by_name.items()):
        s = uni_series[sym]
        x = extras_for(sym, s)
        redo = False
        if any(f["setup"] == "A5" for f in found):
            pm = get_past(sym)
            if pm and pm.get("reports"):
                x.past_moves = [mv["move"] for mv in pm["moves"]]
                redo = True
            extra_block.append(sym)
        if any(f["setup"] == "A6" for f in found):
            sd = get_straddle(sym)
            if sd and sd.get("ok") and sd.get("iv") and s.rv20[-1]:
                x.iv_rv = sd["iv"] / (s.rv20[-1] * (252 ** 0.5))
                redo = True
            extra_block.append(sym)
        if redo:
            new = rules.evaluate(s, s.n - 1, m, x, ids={"A5", "A6"})
            kept = [f for f in found if f["setup"] not in ("A5", "A6")] + new
            flags = [f for f in flags if f["symbol"] != sym] + kept
            flags_by_name[sym] = kept
            if not kept:
                del flags_by_name[sym]
    etrade_next = earn.etrade_dates(sorted(set(block_syms)), 20.0) if use_etrade and block_syms else {}
    block: list[dict] = []
    for sym in dict.fromkeys(block_syms + [s for s in extra_block if s in cal_rows and earn_sessions[s] <= BLOCK_SESSIONS]):
        s = uni_series.get(sym) or all_series.get(sym)
        sd = get_straddle(sym)
        pm = get_past(sym) if sym in uni_series else None
        i = s.n - 1
        trend = {
            "trend": ("up" if s.c[i] > s.sma50[i] > (s.sma200[i] or 1e18) else "down" if (s.sma50[i] and s.sma200[i] and s.c[i] < s.sma50[i] < s.sma200[i]) else "mixed")
            if s.sma50[i] is not None else "MISSING",
            "rs63Pct": _round(m.rs_pct(s.dates[i], m.rs_of(sym, i)), 3) if sym in uni_series and m.rs_pct(s.dates[i], m.rs_of(sym, i)) is not None else "MISSING",
            "stretch": _round(s.stretch[i], 2) if s.stretch[i] is not None else "MISSING",
            "sectorFund": sector_of.get(sym) or "MISSING",
            "sectorTrend": ("below SMA50" if m.fund_below_sma50(sector_of.get(sym), s.dates[i]) else "above SMA50")
            if m.fund_below_sma50(sector_of.get(sym), s.dates[i]) is not None else "MISSING",
        }
        row = earn.block_row(cal_rows[sym], s, earn_sessions[sym], pm, sd, etrade_next.get(sym), trend)
        row["inWatchlistOrHeld"] = sym in watch_held
        row["why"] = "watchlist or held name" if sym in watch_held else "A5 or A6 armed"
        block.append(row)
    block.sort(key=lambda r: (r["reportDate"], r["symbol"]))
    mark("second pass (etrade, earnings block)", t)

    # ---- 7. history ------------------------------------------------------
    t = clock.monotonic()
    hist_cached = store.kv_get("history")
    if hist_cached is not None and not args.recompute_history and (now - hist_cached[0]).days < HISTORY_TTL_DAYS:
        lines, hist_note = hist_cached[1], f"stored {hist_cached[0].isoformat(timespec='seconds')}"
    elif ctx.deadline.remaining() < 60:
        lines, hist_note = (hist_cached[1] if hist_cached else {}), "not recomputed: the command deadline was near"
        warnings.append("2-year lines not recomputed: the command deadline was near")
    else:
        conn2 = loader.connect_ro()
        adj = loader.load_series(conn2, [s for s in fresh if s in all_series] + [g for g in gauges if g in all_series], adjusted=True)
        conn2.close()
        adj_uni = {s: adj[s] for s in fresh if s in adj}
        adj_funds = {f: adj[f] for f in gauges if f in adj}
        hm = Market(adj_uni, adj.get("SPY"), adj_funds)
        lines = history.run(adj_uni, hm, sector_of)
        store.kv_put("history", lines, now)
        hist_note = "computed now"
    mark("2-year lines", t)

    # ---- 8. rank ---------------------------------------------------------
    read = rank.market_read(m, target)
    ranks = m.sector_ranks(target)
    scored_flags = list(flags)
    for f in scored_flags:
        f["group"] = "held" if f["symbol"] in held else "watchlist" if f["symbol"] in watch_all else "wider"
        f["asOf"] = f["asOfDate"]
        f["source"] = "daily bars (woden-data store, yahoo_chart)"
        f["history"] = (lines.get(f["setup"]) or {}).get("text", "MISSING")
    rank.score_flags(
        scored_flags, m=m, series=uni_series, date=target, read=read, sector_of=sector_of, ranks=ranks, history=lines,
        watch_held=watch_held, asked=asked, earn_sessions=earn_sessions,
    )

    # ---- 9. hot list -----------------------------------------------------
    run_day = target
    reporting_soon = sorted(
        (
            {"symbol": s, "date": r["date"], "time": r["time"], "sessions": earn_sessions[s], "dv": liq.get(s, {}).get("dollarVolume", 0)}
            for s, r in cal_rows.items() if s in uni_series and s not in watch_held and earn_sessions[s] <= 2
        ),
        key=lambda r: -r["dv"],
    )
    wider_ranked = [f for f in scored_flags if f["group"] == "wider"]
    prev_hot = store.load_hot()
    hot = sstore.update_hot(prev_hot, run_day, wider_ranked, reporting_soon)
    hot_doc = {
        "v": 1, "asOf": run_ct, "source": "woden-data evening-scan", "basisDate": target,
        "symbols": list(hot), "names": hot,
    }

    # ---- 10. output ------------------------------------------------------
    cal_by_sym = cal_rows
    rows = []
    for sym in watch_all:
        if sym in uni_series and types.get(sym, "EQUITY") == "EQUITY":
            s = uni_series[sym]
            rows.append(_name_row(sym, s, s.n - 1, m, flags_by_name.get(sym, []), cal_by_sym.get(sym), "held" if sym in held else "watchlist", sector_of.get(sym)))
        elif sym in all_series and types.get(sym, "EQUITY") != "EQUITY":
            s = all_series[sym]
            rows.append({"symbol": sym, "group": "watchlist", "status": "gauge (fund: no setup flag)", "asOf": s.dates[-1], "close": _round(s.c[-1]),
                         "dayMovePct": _round((s.c[-1] / s.c[-2] - 1) * 100, 2),
                         "dayMoveText": pct_text((s.c[-1] / s.c[-2] - 1) * 100), "setups": []})
        else:
            why = rejected.get(sym) or next((n["reason"] for n in not_scanned if n["symbol"] == sym), "MISSING: no stored bars")
            rows.append({"symbol": sym, "group": "watchlist", "status": "MISSING", "reason": why, "setups": []})
    for sym in held:
        if sym not in watch_all and sym in uni_series:
            s = uni_series[sym]
            rows.append(_name_row(sym, s, s.n - 1, m, flags_by_name.get(sym, []), cal_by_sym.get(sym), "held", sector_of.get(sym)))
    wl_flags = [f for f in scored_flags if f["group"] in ("watchlist", "held")]
    wide_flags = wider_ranked
    by_setup: dict[str, dict] = {}
    for r in rules.RULES:
        mine = [f for f in scored_flags if f["setup"] == r["id"]]
        by_setup[r["id"]] = {
            "name": r["name"], "bucket": r["bucket"], "side": r["side"], "flags": len(mine),
            "watchlist": sum(1 for f in mine if f["group"] != "wider"), "wider": sum(1 for f in mine if f["group"] == "wider"),
            "history": (lines.get(r["id"]) or {}).get("text"),
        }
    missing_inputs = {
        "A5": "average move of the last 8 reports: the free source gives 4" if recent else "no report on the last 3 sessions",
        "A6": "IV/RV needs an E*TRADE straddle per armed name (cap %d per run)" % earn.MAX_STRADDLES,
        "A7": "VIX9D above VIX: no stored history",
        "A8": "no material news tag supplied (lane L4 not merged): use --news-tag SYM:up|down" if not news else "tags supplied: %d" % len(news),
        "S1": "fundamentals not checked (use `fundamentals SYM` on a flagged name)",
        "S2": "no dividend input (state/dividends.json): the rule gives no flag" if not dividends else "dividend input read",
        "S3": "driver map holds crude (XLE) only: the 10-year yield for banks has no stored bars",
    }
    seconds = round(clock.monotonic() - t0, 1)
    data = {
        "source": "woden-data evening-scan (daily bars: woden-data store, Yahoo chart; calendar: Nasdaq; options: E*TRADE)",
        "asOf": run_ct, "basisDate": target,
        "universe": {
            "total": len(members), "scanned": len(fresh), "gauges": len(gauge_members), "notScanned": len(not_scanned),
            "core": {"members": len(core["members"]), "passingFilter": core["passing"], "note": f"{core_note}; {CORE_TTL_NOTE}",
                     "builtAt": core.get("builtAt"), "minDollarVolume20d": _round(core.get("minDollarVolume"), 0),
                     "optionCheck": "Nasdaq Trader optionable list (open interest 500 at the nearest monthly expiry is not checked per name)"},
            "watchlist": len(watch_all), "held": held, "reportersNext10Sessions": len(liquid_reporters), "movers": len(mover_syms),
            "overlap": "a name counts once; reasons per name are in the file",
        },
        "market": {
            "read": read, "breadthAboveSma50": _round(m.breadth(target), 3), "universeForRs63": m.universe_size(target),
            "sectorRanks20dVsSpy": [{"fund": f, "excessPct": round(v * 100, 2)} for f, v in ranks],
        },
        "rules": by_setup, "rulesNeedingInputs": missing_inputs,
        "flagCount": len(scored_flags),
        "watchlist": {"count": len(watch_all), "names": rows, "flags": wl_flags},
        "wider": {"flagCount": len(wide_flags), "shown": min(args.top, len(wide_flags)), "flags": wide_flags[: args.top]},
        "earnings": {
            "windowSessions": BLOCK_SESSIONS, "from": (target_d + timedelta(days=1)).isoformat(), "calendarSource": "nasdaq_earnings",
            "calendarDaysFailed": cal_failed, "reportersInWindow": sum(1 for s in earn_sessions.values() if s <= BLOCK_SESSIONS),
            "block": block,
            "note": "Watchlist and held names are always shown. Wider names are shown when A6 (before the report) or A5 (after it) is armed.",
        },
        "hot": hot_doc,
        "history": {k: v for k, v in lines.items()}, "historyNote": hist_note,
        "notScanned": not_scanned[:60],
        "scale": {
            "seconds": seconds, "stepSeconds": timings, "symbolsInUniverse": len(members), "symbolsScanned": len(fresh),
            "barRowsRead": bar_rows, "historyNames": (lines.get("_scan") or {}).get("namesScanned"),
            "historyBarsEvaluated": (lines.get("_scan") or {}).get("barsEvaluated"), "httpRequests": ctx.http.requests_made,
            "barRefresh": refresh_info, "straddlesRun": earn.MAX_STRADDLES - straddle_budget,
        },
    }
    if not args.no_write:
        store.save_flags(target, scored_flags)
        store.save_hot(hot)
        _write_json(ws / "state" / "watch_hot.json", hot_doc)
        _write_json(ws / "state" / "evening_scan.json", {**data, "wider": {**data["wider"], "flags": wide_flags, "shown": len(wide_flags)}})
        data["files"] = {"hot": str(ws / "state" / "watch_hot.json"), "full": str(ws / "state" / "evening_scan.json"), "sqlite": str(store.path)}
    conn.close()
    if not_scanned:
        warnings.append(f"{len(not_scanned)} universe name(s) not scanned (no fresh bar): first {', '.join(n['symbol'] for n in not_scanned[:8])}")
    return Result(data, warnings)
