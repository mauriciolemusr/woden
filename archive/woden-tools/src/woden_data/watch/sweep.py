"""One watch sweep and the other tasks of `watch-sweep` (design 2.3, 2.4). No model call, no message, no trade.

A sweep: pull quotes -> one `watch_ticks` row per symbol (a symbol with no quote is `MISSING`) -> values -> triggers T1 to T7
-> action (wake file for a strong, combined or held trigger; else the board) -> board file -> log line.
"""

import datetime as dt
import json
import time

from .. import clock
from . import base as base_mod
from . import board as board_mod
from . import feed as feed_mod
from . import pace as pace_mod
from . import rules, schedule, store, triggers, universe as universe_mod, values, wakes

BASE_TOLERANCE = 0.005  # a base whose close differs from the E*TRADE prior close by more than this is stale: not used


def log_line(text: str, now_ct: dt.datetime) -> None:
    path = rules.log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(f"{now_ct:%Y-%m-%d %H:%M:%S} CT {text}\n")


def counts_text(counts: dict) -> str:
    return " ".join(f"{t}={counts.get(t, 0)}" for t in rules.TRIGGER_TYPES)


def _now(now):
    return now or clock.now()


def _sector_moves(rows: dict[str, dict]) -> dict[str, float | None]:
    return {s: values.ratio(r.get("last"), r.get("prev_close")) for s, r in rows.items() if s in rules.FUNDS}


def _usable(eff: dict, prev_close, day: str, session: str) -> bool:
    """After the close a base built from today's bar is good (it is for the next session). Before and in the session the base
    must hold the prior session: its close must match the E*TRADE prior close."""
    if not eff.get("close") or not prev_close:
        return True
    if str(eff.get("asOfDate") or "") >= day:
        return session == "post"
    return abs(eff["close"] / prev_close - 1) <= BASE_TOLERANCE


def _decide(conn, day: str, now_ct: dt.datetime, sym: str, cand, held: bool) -> tuple[str, bool]:
    """('analysis' | 'board', combo). Strong, 2 triggers in one direction inside 30 minutes, or a held name starts an analysis;
    one analysis per name per 60 minutes unless a strong trigger of a new type fires."""
    mine = store.triggers_of_day(conn, day, sym)
    combo = cand.direction != "none" and any(
        t["direction"] == cand.direction and t["type"] != cand.type and t["action"] != "suppressed"
        and (now_ct - dt.datetime.fromisoformat(t["ts_ct"])).total_seconds() <= rules.COMBO_MINUTES * 60 for t in mine
    )
    if not (cand.strong or combo or held):
        return "board", combo
    recent = [t for t in mine if t["action"] == "analysis"
              and (now_ct - dt.datetime.fromisoformat(t["ts_ct"])).total_seconds() < rules.ANALYSIS_GAP_MINUTES * 60]
    if recent and not (cand.strong and cand.type not in {t["type"] for t in recent}):
        return "board", combo
    return "analysis", combo


def _record(conn, day, slot, now_ct, sym, cand, price, universe, waker, warnings) -> dict | None:
    """Store the trigger (once per type, name, level and day), choose its action, and write the wake file when it starts an analysis."""
    held = sym in universe.held
    action, combo = _decide(conn, day, now_ct, sym, cand, held)
    cur = conn.execute(
        "INSERT OR IGNORE INTO triggers(day, slot, ts_ct, symbol, type, level_key, direction, strong, price, summary, data, action) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (day, slot, now_ct.isoformat(timespec="seconds"), sym, cand.type, cand.level_key, cand.direction, int(cand.strong), price,
         cand.summary, json.dumps(cand.data), action),
    )
    if cur.rowcount == 0:
        return None
    wake_path = None
    if action == "analysis":
        kind = "trigger:" + ("T6" if cand.type == "T6s" else cand.type)
        data = {**cand.data, "trigger": cand.type, "level": cand.level_key, "direction": cand.direction, "strong": cand.strong,
                "combo": combo, "held": held}
        try:
            wake_path = waker(wakes.SOURCE, kind, sym, cand.summary, data, f"watch:{day}:{sym}:{cand.type}:{cand.level_key}")
        except Exception as error:  # a broken wake writer must not stop the sweep: the trigger stays on the board
            warnings.append(f"wake write failed for {sym} {cand.type} ({type(error).__name__}); trigger kept on the board")
            action = "board"
        else:
            action = "analysis" if wake_path else "deduped"
        conn.execute("UPDATE triggers SET action=?, wake_path=? WHERE day=? AND symbol=? AND type=? AND level_key=?",
                     (action, str(wake_path) if wake_path else None, day, sym, cand.type, cand.level_key))
    return {"symbol": sym, "type": cand.type, "level": cand.level_key, "direction": cand.direction, "strong": cand.strong,
            "action": action, "combo": combo, "summary": cand.summary, "wake": str(wake_path) if wake_path else None}


def _thin_gate(conn, day, slot, sym, cand, thin: bool) -> bool:
    """A thin quote (spread over 1%) needs the same trigger on 2 sweeps in a row. True = fire now."""
    key = (day, sym, cand.type, cand.level_key)
    row = conn.execute("SELECT slot FROM pending WHERE day=? AND symbol=? AND type=? AND level_key=?", key).fetchone()
    if not thin:
        if row:
            conn.execute("DELETE FROM pending WHERE day=? AND symbol=? AND type=? AND level_key=?", key)
        return True
    if row and row["slot"] < slot:
        return True
    conn.execute("INSERT OR REPLACE INTO pending(day, symbol, type, level_key, slot) VALUES (?,?,?,?,?)", (*key, slot))
    return False


def evaluate_name(sym, tick, history, eff, levels, entry, slot, universe, sector_moves, market_move):
    """All candidates of one name for this sweep."""
    session, minute = tick["session"], schedule.minutes(slot)
    out: list = []
    if session == "regular":
        prev = next((h for h in reversed(history) if h.get("last") is not None), None)
        out += triggers.t1(sym, tick, prev, eff, levels)
        out += triggers.t2(sym, tick, eff, entry)
        out += triggers.t3(sym, tick, eff, minute)
        out += triggers.t4(sym, tick, eff)
        out += triggers.t5(sym, tick, eff, values.gap_minutes(slot, history))
        fund = universe.sector.get(sym)
        out += triggers.t6(sym, tick, eff, fund, sector_moves.get(fund) if fund else None, market_move)
        if slot == "08:35":
            out += triggers.t7(sym, tick, eff, levels)
    elif session == "pre":
        out += triggers.t7(sym, tick, eff, levels)
    return out


def run_sweep(now=None, slot: str | None = None, fetch_fn=feed_mod.fetch, waker=None, universe=None, conn=None,
              fetch_seconds: float = rules.FEED_SECONDS) -> dict:
    t0 = time.monotonic()
    now = _now(now)
    now_ct = schedule.to_ct(now)
    day_d = now_ct.date()
    if slot:
        session = schedule.session_of(day_d, slot)
        if session is None:
            return {"task": "sweep", "status": "skipped", "reason": f"{slot} is not a sweep slot on {day_d} ({schedule.day_kind(day_d)} day)"}
    else:
        found = schedule.find_slot(now_ct)
        if not found:
            kind = schedule.day_kind(day_d)
            return {"task": "sweep", "status": "skipped", "reason": f"{day_d} is closed" if kind == "closed" else f"no sweep slot within {rules.SWEEP_TOLERANCE_MIN} minutes of {now_ct:%H:%M} CT"}
        slot, session = found
    day = day_d.isoformat()
    expected = len(schedule.slots_for(day_d))
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    universe = universe or universe_mod.build()
    waker = waker or wakes.writer()
    warnings = list(universe.warnings)
    bases = store.load_base(conn)
    entries, levels_asof = base_mod.read_levels_file()
    if not bases and not entries:
        warnings.append("no base values and no levels file: run `watch-sweep --task build-base`; no level triggers this sweep")
    sweep_id = store.insert_sweep(conn, day, slot, session, now.isoformat(timespec="seconds"), [])
    conn.commit()

    feed = fetch_fn(universe.symbols, fetch_seconds)
    warnings += feed.errors
    rows = {s: feed_mod.row_from_quote(s, feed.items.get(s), session, now, day, slot, sweep_id) for s in universe.symbols}
    for sym, why in feed_mod.rejected(rows).items():  # a bad quote is a MISSING row: no value, no trigger
        rows[sym] = feed_mod.row_from_quote(sym, None, session, now, day, slot, sweep_id)
        warnings.append(f"WARNING quote of {sym} not used: {why}")
    history = store.ticks_of_day(conn, day, before_slot=slot)
    sector_moves = _sector_moves(rows)
    market_move = sector_moves.get(rules.MARKET)
    early = schedule.day_kind(day_d) == "early"
    curve_ok = session == "regular" and conn.execute(
        "SELECT COUNT(DISTINCT day) n FROM watch_ticks WHERE slot=? AND day<?", (schedule.CLOSE_PRINT_SLOT, day)).fetchone()["n"] >= rules.OWN_CURVE_DAYS
    effective: dict[str, dict] = {}
    levels_of: dict[str, list] = {}
    stale_base = []
    for sym in universe.symbols:
        row = rows[sym]
        if sym in rules.FUNDS:
            eff = {}
        else:
            eff = base_mod.effective(bases.get(sym), entries.get(sym))
            if not _usable(eff, row.get("prev_close"), day, session):
                stale_base.append(sym)
                eff = {"gaps": [], "levelsSource": "none"}
        effective[sym] = eff
        levels_of[sym] = base_mod.level_list(eff, entries.get(sym)) if eff else []
        if row["status"] != "MISSING":
            curve = pace_mod.own_curve(store.volume_samples(conn, sym, day)) if curve_ok else None
            sector_fund = universe.sector.get(sym)
            row.update(values.compute(row, history.get(sym, []), eff, slot, session == "regular",
                                      sector_moves.get(sector_fund) if sector_fund else None, market_move, curve, early))
    if stale_base:
        warnings.append(f"base values older than the E*TRADE prior close, not used for {len(stale_base)} name(s): {', '.join(stale_base[:8])}")
    missing = [s for s, r in rows.items() if r["status"] == "MISSING"]
    stale = [s for s, r in rows.items() if r["status"] == "STALE"]
    bad = [s for s, r in rows.items() if r["status"] in ("DELAYED", "INVALID")]
    if bad:
        warnings.append(f"WARNING quote status DELAYED or INVALID for: {', '.join(bad)}")
    store.insert_ticks(conn, list(rows.values()))
    status = "error" if len(missing) == len(rows) else "partial" if missing else "ok"
    store.finish_sweep(conn, sweep_id, time.monotonic() - t0, len(rows), len(rows) - len(missing), len(missing), len(stale), status, warnings)
    conn.commit()

    fired: list[dict] = []
    if status != "error":
        for sym in universe.stocks:
            tick = rows[sym]
            if tick["status"] != "OK":
                continue  # STALE, DELAYED, INVALID or MISSING: no trigger
            thin = tick.get("spread") is not None and tick["spread"] > rules.THIN_SPREAD
            for cand in evaluate_name(sym, tick, history.get(sym, []), effective[sym], levels_of[sym], entries.get(sym), slot,
                                      universe, sector_moves, market_move):
                if _thin_gate(conn, day, slot, sym, cand, thin):
                    rec = _record(conn, day, slot, now_ct, sym, cand, tick["last"], universe, waker, warnings)
                    if rec:
                        fired.append(rec)
        if session == "regular":
            names = universe.sector_names()
            for fund in rules.SECTOR_FUNDS:
                tick = rows.get(fund)
                if tick and tick["status"] == "OK":
                    for cand in triggers.t6s(fund, tick, market_move, names.get(fund, [])):
                        rec = _record(conn, day, slot, now_ct, fund, cand, tick["last"], universe, waker, warnings)
                        if rec:
                            fired.append(rec)
        conn.commit()
    extras: dict = {}
    if slot == schedule.close_check_slot(day_d):
        extras["closeCheck"] = board_mod.close_check(conn, day, slot)
    if slot == schedule.close_print_slot(day_d):
        extras["grades"] = board_mod.grade(conn, day)
    board = board_mod.refresh(conn, day, universe, {s: effective[s] for s in effective}, now_ct)
    counts = store.trigger_counts(conn, day)
    seconds = time.monotonic() - t0
    conn.execute("UPDATE sweeps SET seconds=? WHERE id=?", (round(seconds, 3), sweep_id))
    conn.commit()
    log_line(f"SWEEP {day} {slot} {session} {status} stored={len(rows) - len(missing)}/{len(rows)} missing={len(missing)} stale={len(stale)} "
             f"sec={seconds:.1f} new={len(fired)} wakes={sum(1 for f in fired if f['action'] == 'analysis')} | triggers today: {counts_text(counts)}", now_ct)
    if own_conn:
        conn.close()
    return {
        "task": "sweep", "day": day, "slot": slot, "session": session, "status": status, "seconds": round(seconds, 2),
        "feedSeconds": round(feed.seconds, 2), "requests": feed.requests, "overBudget": seconds >= 10.0,
        "expectedSweepsToday": expected, "symbols": len(rows), "stored": len(rows) - len(missing), "missingSymbols": missing, "staleSymbols": stale,
        "levelsFile": levels_asof or "MISSING", "baseNames": len(bases), "source": rules.SOURCE, "asOf": now_ct.isoformat(timespec="seconds"),
        "newTriggers": fired, "triggerCountsToday": counts, "board": {"entries": len(board["entries"])}, "warnings": warnings, **extras,
    }


def run_news_hit(symbol: str, tier: str = "std", news_id: str | None = None, news_time: str | None = None, now=None,
                 fetch_fn=feed_mod.fetch, waker=None, universe=None, conn=None) -> dict:
    """T8: `news-watch` put a material tag on `symbol`. Pull one quote at once; do not wait for the next sweep."""
    now = _now(now)
    now_ct = schedule.to_ct(now)
    day_d = now_ct.date()
    day = day_d.isoformat()
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    universe = universe or universe_mod.build()
    waker = waker or wakes.writer()
    symbol = symbol.upper()
    news_id = news_id or f"{now_ct:%H%M%S}"
    session = (schedule.session_of(day_d, (schedule.find_slot(now_ct) or ("", ""))[0]) or "closed") if schedule.day_kind(day_d) != "closed" else "closed"
    hhmm = f"N{now_ct:%H%M%S}"
    feed = fetch_fn([symbol, rules.MARKET], 8.0)
    row = feed_mod.row_from_quote(symbol, feed.items.get(symbol), session, now, day, hhmm, 0)
    warnings = list(feed.errors)
    market_row = feed_mod.row_from_quote(rules.MARKET, feed.items.get(rules.MARKET), session, now, day, hhmm, 0)
    why = feed_mod.rejected({rules.MARKET: market_row, symbol: row}).get(symbol)
    if why:  # a bad quote is a MISSING row: no trigger
        row = feed_mod.row_from_quote(symbol, None, session, now, day, hhmm, 0)
        warnings.append(f"WARNING quote of {symbol} not used: {why}")
    if row["status"] == "MISSING":
        warnings.append(f"{symbol}: no quote returned")
    row.update(values.compute(row, [], None, "08:30", False, None, None))
    price_at_news = None
    if news_time:
        before = conn.execute("SELECT last, ts_utc FROM watch_ticks WHERE symbol=? AND last IS NOT NULL AND ts_utc<=?", (symbol, news_time)).fetchall()
        price_at_news = max(before, key=lambda r: r["ts_utc"])["last"] if before else None
    moved = values.ratio(row.get("last"), price_at_news)
    store.insert_ticks(conn, [{**row, "sweep_id": None}])
    fired = []
    if row["status"] in ("OK", "STALE", "DELAYED"):
        cands = triggers.t8(symbol, row, symbol in universe.held, tier, news_id, moved)
        for cand in cands:
            rec = _record(conn, day, hhmm, now_ct, symbol, cand, row["last"], universe, waker, warnings)
            if rec:
                fired.append(rec)
    conn.commit()
    board = board_mod.refresh(conn, day, universe, store.load_base(conn), now_ct)
    counts = store.trigger_counts(conn, day)
    log_line(f"NEWS-HIT {symbol} tier={tier} new={len(fired)} | triggers today: {counts_text(counts)}", now_ct)
    if own_conn:
        conn.close()
    return {"task": "news-hit", "symbol": symbol, "last": row.get("last"), "asOf": row["as_of"], "source": rules.SOURCE,
            "sinceNewsPct": None if moved is None else round(moved * 100, 2), "newTriggers": fired, "triggerCountsToday": counts,
            "board": {"entries": len(board["entries"])}, "warnings": warnings}


def run_build_base(loader, now=None, symbols=None, remaining=lambda: 1e9, universe=None, conn=None) -> dict:
    """Store the daily base values (SMA, ATR, 20-day volume, highs, lows, gap edges) from the `technicals` numbers."""
    now_ct = schedule.to_ct(_now(now))
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    universe = universe or universe_mod.build()
    names = symbols or universe.stocks
    good, failed = base_mod.build(loader, names, remaining)
    for sym, data in good.items():
        store.save_base(conn, sym, now_ct.date().isoformat(), data)
    conn.commit()
    log_line(f"BUILD-BASE built={len(good)} failed={len(failed)}", now_ct)
    if own_conn:
        conn.close()
    return {"task": "build-base", "built": len(good), "failed": failed, "asked": len(names), "source": "technicals (daily bars)",
            "asOf": now_ct.isoformat(timespec="seconds")}


def run_board_check(now=None, slot: str | None = None, universe=None, conn=None) -> dict:
    now_ct = schedule.to_ct(_now(now))
    slot = slot or board_mod.nearest_check_slot(now_ct)
    if not slot:
        return {"task": "board-check", "status": "skipped", "reason": f"{now_ct:%H:%M} CT is not near a board check ({', '.join(board_mod.CHECK_SLOTS)})"}
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    universe = universe or universe_mod.build()
    board = board_mod.check(conn, now_ct.date().isoformat(), slot, universe, store.load_base(conn), now_ct)
    log_line(f"BOARD-CHECK {slot} entries={len(board['entries'])}", now_ct)
    if own_conn:
        conn.close()
    return {"task": "board-check", "status": "ok", "slot": slot, "entries": board["entries"], "checks": board["checks"], "notScored": board["notScored"]}


def run_close_check(now=None, conn=None) -> dict:
    now_ct = schedule.to_ct(_now(now))
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    out = board_mod.close_check(conn, now_ct.date().isoformat(), schedule.close_check_slot(now_ct.date()))
    if own_conn:
        conn.close()
    return {"task": "close-check", "checked": out}


def run_grade(now=None, conn=None) -> dict:
    now_ct = schedule.to_ct(_now(now))
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    out = board_mod.grade(conn, now_ct.date().isoformat())
    if own_conn:
        conn.close()
    return {"task": "grade", **out}


def run_day_report(day: str | None = None, now=None, conn=None) -> dict:
    """Did all sweeps of the day run? Counts stored sweeps against the slots, the slowest sweep, missing symbols, triggers by type."""
    now_ct = schedule.to_ct(_now(now))
    day = day or now_ct.date().isoformat()
    day_d = dt.date.fromisoformat(day)
    own_conn = conn is None
    conn = conn or store.connect(rules.db_path())
    slots = schedule.slots_for(day_d)
    got = {r["slot"]: dict(r) for r in conn.execute("SELECT * FROM sweeps WHERE day=?", (day,))}
    out: dict = {"task": "day-report", "day": day, "dayKind": schedule.day_kind(day_d)}
    for name in ("regular", "pre", "post"):
        want = [s for s, ses in slots if ses == name]
        have = [s for s in want if got.get(s, {}).get("status") in ("ok", "partial")]
        out[name] = {"expected": len(want), "stored": len(have), "absent": [s for s in want if s not in have]}
    secs = [g["seconds"] for g in got.values() if g["seconds"] is not None]
    out["slowestSeconds"] = round(max(secs), 2) if secs else "MISSING"
    out["sweepsOver10s"] = [s for s, g in got.items() if (g["seconds"] or 0) >= 10]
    out["missingRows"] = conn.execute("SELECT COUNT(*) n FROM watch_ticks WHERE day=? AND status='MISSING'", (day,)).fetchone()["n"]
    out["triggerCounts"] = store.trigger_counts(conn, day)
    out["tickRows"] = conn.execute("SELECT COUNT(*) n FROM watch_ticks WHERE day=?", (day,)).fetchone()["n"]
    if own_conn:
        conn.close()
    return out
