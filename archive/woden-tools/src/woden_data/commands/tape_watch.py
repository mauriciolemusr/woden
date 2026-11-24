"""`tape-watch`: one pass of the held-names watcher (v2 lane L3, design 4.1 and 4.2). No model.

READ ONLY. This command never sends a broker instruction and never sells. Its only
outputs are a JSON report, its own SQLite file (`var/tape_watch.db`) and wake files (`wake.py`).

Each pass, for every held name (exits plans + portfolio stock positions):
  - price = mid of bid/ask (never last); STALE (older than 5 min in session) or delayed = no trigger
  - cut level / target level  -> wake kind `cut` / `target`   (levels file, then plan, then triggers.json)
  - 5% day move               -> wake kind `move5`
  - price shock               -> wake kind `shock`  (stock 3% in 10 min; option mid 25% in 10 min)
  - option value vs cost      -> shown each pass; option mid vs plan `ref_option_mid_*` -> `cut` / `target`
  - alerts inbox (own fills)  -> listed, logged in `fills`; no wake kind exists for a fill (contract v1)
A cut/target hit on a thin quote (spread over 1%) needs 2 passes in a row. A wake is deduped for 6 h.
The launcher (`wake.launch_pending`, run by scripts/tape_watch.py) starts ONE Woden analysis per file.
"""

import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from .. import config, etrade_bridge, output, wake
from ..core import Context, Result
from ..errors import UsageError

NAME = "tape-watch"
HELP = "One pass of the held-names watcher: price vs cut level and target, option value, 5%% moves, price shock, fills. Read only; writes wake files."
DEFAULT_TIMEOUT = 50.0

HOME = Path(r"C:\Users\you\AppData\Local\hermes\profiles\woden")
EXITS_DIR = HOME / "workspace" / "exits"
LEVELS_FILE = HOME / "workspace" / "state" / "watch_levels.json"
TRIGGERS_FILE = HOME / "workspace" / "triggers.json"
PORTFOLIO_FILE = HOME / "workspace" / "state" / "portfolio_state.json"
DB_FILE = config.ROOT / "var" / "tape_watch.db"

DEAD_STATUS = ("filled", "can" + "celled")  # plan status words (data values)
MOVE5_PCT = 5.0
SHOCK_PCT = 3.0  # stock, inside SHOCK_WINDOW_MIN
OPT_SHOCK_PCT = 25.0  # option mid, inside SHOCK_WINDOW_MIN
SHOCK_WINDOW_MIN = 10
SHOCK_MIN_AGE_MIN = 3  # the compared sample must be at least this old
THIN_SPREAD_PCT = 1.0
STALE_SECONDS = 300
QUOTE_BATCH = 25
KEEP_DAYS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS tape_samples (
    ts TEXT NOT NULL, key TEXT NOT NULL, mid REAL NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (ts, key)
);
CREATE TABLE IF NOT EXISTS tape_hits (key TEXT PRIMARY KEY, count INTEGER NOT NULL, last_ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fills (
    alert_id TEXT PRIMARY KEY, seen_ts TEXT NOT NULL, alert_ts TEXT, symbol TEXT, text TEXT NOT NULL
);
"""


def add_arguments(parser) -> None:
    parser.add_argument("--exits-dir", metavar="DIR", default=str(EXITS_DIR), help="holding plans (default: Woden workspace/exits)")
    parser.add_argument("--levels", metavar="FILE", default=str(LEVELS_FILE), help="watch_levels.json (L7)")
    parser.add_argument("--triggers", metavar="FILE", default=str(TRIGGERS_FILE), help="triggers.json (stock_stop fallback)")
    parser.add_argument("--portfolio", metavar="FILE", default=str(PORTFOLIO_FILE), help="portfolio_state.json (extra held stock names)")
    parser.add_argument("--wake-dir", metavar="DIR", help="wake folder (default: env WODEN_WAKE_DIR, else Woden workspace/state/wake)")
    parser.add_argument("--db", metavar="FILE", default=str(DB_FILE), help="own SQLite file (default var/tape_watch.db)")
    parser.add_argument("--no-wake", action="store_true", help="report only; write no wake file")
    parser.add_argument("--test-cut", action="append", default=[], metavar="SYM=PRICE", help="test: replace the cut level of SYM (wake marked test)")
    parser.add_argument("--test-target", action="append", default=[], metavar="SYM=PRICE", help="test: replace the target level of SYM (wake marked test)")
    parser.add_argument("--quotes-file", metavar="FILE", help="fixture: JSON list of E*TRADE quote items instead of a live read")
    parser.add_argument("--alerts-file", metavar="FILE", help="fixture: alerts JSON instead of `woden-etrade alerts`")


# ------------------------------------------------------------------ holdings and levels


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _listify(value) -> list[float]:
    items = value if isinstance(value, list) else [value] if value is not None else []
    return [x for x in (_num(i) for i in items) if x is not None]


def load_plans(exits_dir) -> list[dict]:
    """Open holding plans: `approved` or `watch`, not closed, not filled. Skips `_*` and `WATCH*` files."""
    plans = []
    for path in sorted(Path(exits_dir).glob("*.json")) if Path(exits_dir).is_dir() else []:
        if path.name.startswith(("_", "WATCH")):
            continue
        plan = _read_json(path)
        if not isinstance(plan, dict) or not plan.get("symbol"):
            continue
        if not (plan.get("approved") or plan.get("watch")) or plan.get("closed") or plan.get("status") in DEAD_STATUS:
            continue
        plan["_file"] = path.name
        plan["symbol"] = str(plan["symbol"]).upper()
        plan["_shares"] = str(plan.get("vehicle", "")).upper() == "SHARES"
        plans.append(plan)
    return plans


def _side(plan: dict) -> str:
    raw = str(plan.get("side") or plan.get("direction") or "").lower()
    if raw in ("down", "short", "bear"):
        return "down"
    if raw in ("up", "long", "bull"):
        return "up"
    return "down" if str(plan.get("right") or "").upper() == "PUT" else "up"


def stock_levels(symbol: str, plans: list[dict], levels: dict | None, triggers: dict | None, tests: dict) -> dict:
    """cut and target of the underlying: levels file, then plan, then triggers.json. Each has a `src`."""
    out = {"cut": None, "target": None, "cut_src": None, "target_src": None, "side": "up"}
    mine = [p for p in plans if p["symbol"] == symbol]
    if mine:
        out["side"] = _side(mine[0])
    row = ((levels or {}).get("symbols") or {}).get(symbol) or {}
    lv_src = f"watch_levels.json asOf {(levels or {}).get('asOf', 'MISSING')}"
    for field in ("cut", "target"):
        value = _num(row.get(field))
        if value is not None:
            out[field], out[field + "_src"] = value, lv_src
            continue
        for plan in mine:
            value = _num(plan.get(field))
            if value is not None:
                out[field], out[field + "_src"] = value, f"plan {plan['_file']} {field}"
                break
            below, above = _listify(plan.get("ref_stock_below")), _listify(plan.get("ref_stock_above"))
            if field == "cut" and below and out["side"] == "up":
                out[field], out[field + "_src"] = max(below), f"plan {plan['_file']} ref_stock_below"
                break
            if field == "target" and above and out["side"] == "up":
                out[field], out[field + "_src"] = min(above), f"plan {plan['_file']} ref_stock_above"
                break
    if out["cut"] is None:
        for entry in (triggers or {}).values():
            if isinstance(entry, dict) and str(entry.get("symbol_match", "")).upper() == symbol and _num(entry.get("stock_stop")) is not None:
                out["cut"], out["cut_src"] = _num(entry["stock_stop"]), "triggers.json stock_stop"
                break
    for field, key in (("cut", "test_cut"), ("target", "test_target")):
        if symbol in tests.get(key, {}):
            out[field], out[field + "_src"] = tests[key][symbol], "TEST (--" + key.replace("_", "-") + ")"
    return out


def held_symbols(plans: list[dict], portfolio: dict | None) -> list[str]:
    names = [p["symbol"] for p in plans]
    for pos in ((portfolio or {}).get("stock") or {}).get("positions") or []:
        if pos.get("symbol") and _num(pos.get("quantity")):
            names.append(str(pos["symbol"]).upper())
    return list(dict.fromkeys(names))


def _tests(items: list[str]) -> dict:
    out = {}
    for item in items:
        sym, _, level = item.partition("=")
        value = _num(level)
        if not sym.strip() or value is None:
            raise UsageError(f"use SYM=PRICE, got {item!r}")
        out[sym.strip().upper()] = value
    return out


# ------------------------------------------------------------------ providers (tests replace these)


def fetch_quotes(symbols: list[str], seconds: float) -> tuple[list[dict], str | None]:
    rows: list[dict] = []
    for i in range(0, len(symbols), QUOTE_BATCH):
        reply = etrade_bridge.stock_quotes(symbols[i : i + QUOTE_BATCH], seconds)
        if reply.status != "ok":
            return rows, reply.reason or "E*TRADE quote failed"
        rows.extend(reply.quotes)
    return rows, None


def _et_exe() -> str:
    exe = Path(sys.executable).with_name("woden-etrade.exe")
    return str(exe) if exe.exists() else "woden-etrade"


def _run_cli(args: list[str], seconds: float) -> tuple[dict | None, str | None]:
    try:
        proc = subprocess.run([_et_exe(), *args], capture_output=True, text=True, timeout=max(5.0, seconds))
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"{type(error).__name__}"
    out = proc.stdout or ""
    start = out.find("{")
    if proc.returncode != 0 or start < 0:
        return None, f"exit {proc.returncode}"
    try:
        return json.loads(out[start:]), None
    except ValueError:
        return None, "bad JSON"


def fetch_option(plan: dict, seconds: float) -> dict:
    """Bid/ask/mid of the held contract from `woden-etrade chains` (read only)."""
    reply, why = _run_cli(
        ["chains", plan["symbol"], "--expiry", str(plan["expiry"]), "--strike-near", str(plan["strike"]), "--strikes", "4"], seconds
    )
    if reply is None:
        return {"status": "MISSING", "reason": f"chains read failed ({why})"}
    data = reply.get("data") or {}
    right = "Put" if str(plan.get("right")).upper() == "PUT" else "Call"
    for pair in data.get("pairs") or []:
        leg = pair.get(right) or {}
        if _num(leg.get("strikePrice")) == _num(plan["strike"]):
            bid, ask = _num(leg.get("bid")), _num(leg.get("ask"))
            out = {"status": "ok", "bid": bid, "ask": ask, "quoteType": data.get("quoteType"), "asOf": reply.get("asOf"), "source": "E*TRADE chains"}
            if bid and ask and bid > 0 and ask >= bid:
                out["mid"] = round((bid + ask) / 2, 3)
            else:
                out["status"], out["reason"] = "MISSING", "no two-sided market"
            return out
    return {"status": "MISSING", "reason": "strike not in the chain"}


def fetch_alerts(seconds: float) -> dict:
    """Alerts inbox (own fills). `woden-etrade alerts` arrives with L1; until then the status is MISSING."""
    reply, why = _run_cli(["alerts"], seconds)
    if reply is None:
        return {"status": "MISSING", "reason": f"woden-etrade alerts not available ({why}); lane L1 adds it", "items": []}
    data = reply.get("data")
    items = data.get("alerts") if isinstance(data, dict) else data
    return {"status": "ok", "items": items if isinstance(items, list) else [], "asOf": reply.get("asOf")}


# ------------------------------------------------------------------ pure checks


def quote_view(item: dict, now: datetime, in_session: bool) -> dict:
    """One normalised quote row. `mid` is None when the quote may not drive a trigger (reason in `note`)."""
    al = item.get("All") if isinstance(item.get("All"), dict) else {}
    bid, ask, prev = _num(al.get("bid")), _num(al.get("ask")), _num(al.get("previousClose"))
    status = str(item.get("quoteStatus") or "")
    qts = item.get("dateTimeUTC")
    qtime = datetime.fromtimestamp(qts, tz=now.tzinfo) if isinstance(qts, (int, float)) else None
    row = {
        "bid": bid, "ask": ask, "prevClose": prev, "quoteStatus": status, "mid": None, "dayPct": None, "spreadPct": None,
        "quoteTime": qtime.isoformat(timespec="seconds") if qtime else "MISSING", "note": None,
    }
    if item.get("delayed") or status.upper() in ("DELAYED", "INVALID"):
        row["note"] = f"LOUD: quote is {'delayed' if item.get('delayed') else status}; no trigger"
        return row
    if not (bid and ask and bid > 0 and ask >= bid):
        row["note"] = "no two-sided market; no price"
        return row
    mid = (bid + ask) / 2
    row["spreadPct"] = round((ask - bid) / mid * 100, 3)
    if in_session and qtime is not None and (now - qtime).total_seconds() > STALE_SECONDS:
        row["note"] = "STALE (last quote older than 5 min); no trigger"
        row["midStale"] = round(mid, 4)
        return row
    row["mid"] = round(mid, 4)
    if prev:
        row["dayPct"] = round((mid / prev - 1) * 100, 3)
    return row


def level_hit(side: str, kind: str, price: float, level: float | None) -> bool:
    """Long (`up`): cut is below, target above. Short/put (`down`): reversed."""
    if level is None:
        return False
    below = (kind == "cut") == (side == "up")
    return price <= level if below else price >= level


def _distance_pct(price, level):
    return None if level is None or not price else round((level / price - 1) * 100, 2)


# ------------------------------------------------------------------ store


def _db(path) -> sqlite3.Connection:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=config.DB_BUSY_TIMEOUT)
    conn.executescript(SCHEMA)
    return conn


def _shock_pct(conn, key: str, mid: float, now: datetime) -> tuple[float | None, str | None]:
    """Move vs the oldest sample inside the window (but at least SHOCK_MIN_AGE_MIN old)."""
    lo = (now - timedelta(minutes=SHOCK_WINDOW_MIN)).isoformat()
    hi = (now - timedelta(minutes=SHOCK_MIN_AGE_MIN)).isoformat()
    row = conn.execute("SELECT MIN(ts), mid FROM tape_samples WHERE key=? AND ts>=? AND ts<=?", (key, lo, hi)).fetchone()
    if not row or row[0] is None or not row[1]:
        return None, None
    return round((mid / row[1] - 1) * 100, 3), row[0]


def _hit_count(conn, key: str, hit: bool, now: datetime) -> int:
    """Passes in a row with this hit. Resets to 0 when the hit ends."""
    if not hit:
        conn.execute("DELETE FROM tape_hits WHERE key=?", (key,))
        return 0
    row = conn.execute("SELECT count FROM tape_hits WHERE key=?", (key,)).fetchone()
    count = (row[0] if row else 0) + 1
    conn.execute("INSERT OR REPLACE INTO tape_hits VALUES (?,?,?)", (key, count, now.isoformat()))
    return count


# ------------------------------------------------------------------ the pass


def session_of(now_ct: datetime) -> str:
    """pre 07:00-08:30, regular 08:30-15:00, post 15:00-19:00 (CT, weekdays). Holidays: lane L1 list."""
    if now_ct.weekday() >= 5:
        return "closed"
    minutes = now_ct.hour * 60 + now_ct.minute
    if 510 <= minutes < 900:
        return "regular"
    if 420 <= minutes < 510:
        return "pre"
    if 900 <= minutes < 1140:
        return "post"
    return "closed"


def _fills(alerts: dict, conn, now: datetime) -> list[dict]:
    new = []
    for item in alerts.get("items") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("subject") or item.get("msgText") or item.get("message") or "").strip()
        alert_id = str(item.get("id") or item.get("alertId") or "")
        if not text or not alert_id or not re.search(r"\b(fill|filled|executed)\b", text, re.I):
            continue
        sym = re.search(r"\b([A-Z]{1,5})\b(?=\s+(?:\d|call|put|share))", text)
        cur = conn.execute(
            "INSERT OR IGNORE INTO fills VALUES (?,?,?,?,?)",
            (alert_id, now.isoformat(), str(item.get("time") or item.get("createTime") or "") or None, sym.group(1) if sym else None, text[:300]),
        )
        if cur.rowcount:
            new.append({"id": alert_id, "time": item.get("time") or item.get("createTime") or "MISSING", "text": text[:300], "symbol": sym.group(1) if sym else None})
    return new


def run(args, ctx: Context) -> Result:
    now = ctx.now().astimezone(wake.CT)
    session = session_of(now)
    in_session = session == "regular"
    tests = {"test_cut": _tests(args.test_cut), "test_target": _tests(args.test_target)}
    plans = load_plans(args.exits_dir)
    levels, triggers, portfolio = _read_json(args.levels), _read_json(args.triggers), _read_json(args.portfolio)
    symbols = held_symbols(plans, portfolio)
    warnings: list[str] = []
    missing: list = []
    if not symbols:
        return Result({"asOf": output.as_of(), "session": session, "holdings": [], "events": [], "wake": [], "note": "no held names"})

    if args.quotes_file:
        raw = _read_json(args.quotes_file)
        items, why = (raw if isinstance(raw, list) else (raw or {}).get("quotes") or []), None
    else:
        items, why = fetch_quotes(symbols, max(5.0, ctx.deadline.remaining() - 25))
    if why:
        warnings.append(f"quotes: {why}")
    by_sym = {str(i.get("symbol") or (i.get("Product") or {}).get("symbol") or "").upper(): i for i in items}
    quotes_asof = output.as_of()

    conn = _db(args.db)
    cutoff = (now - timedelta(days=KEEP_DAYS)).isoformat()
    events: list[dict] = []
    holdings: list[dict] = []
    date = f"{now:%Y-%m-%d}"
    with closing(conn):
        # --- stocks
        stock_rows: dict[str, dict] = {}
        for sym in symbols:
            item = by_sym.get(sym)
            if item is None:
                missing.append({"symbol": sym, "source": "E*TRADE quotes", "reason": "no quote row"})
                holdings.append({"symbol": sym, "kind": "STOCK", "price": "MISSING"})
                continue
            q = quote_view(item, now, in_session)
            if q["note"]:
                warnings.append(f"{sym}: {q['note']}")
            lv = stock_levels(sym, plans, levels, triggers, tests)
            stock_rows[sym] = q
            held = {"symbol": sym, "kind": "STOCK", "side": lv["side"], "price": q, "asOf": quotes_asof, "source": "E*TRADE quotes"}
            for field in ("cut", "target"):
                held[field] = {"level": lv[field] if lv[field] is not None else "MISSING", "src": lv[field + "_src"],
                               "distancePct": _distance_pct(q["mid"], lv[field])}
            holdings.append(held)
            mid = q["mid"]
            if mid is None:
                continue
            base = {"price": mid, "bid": q["bid"], "ask": q["ask"], "prevClose": q["prevClose"], "dayPct": q["dayPct"],
                    "spreadPct": q["spreadPct"], "session": session, "asOf": quotes_asof, "source": "E*TRADE quotes",
                    "quoteTime": q["quoteTime"]}
            testing = any(sym in tests[k] for k in tests)
            for kind in ("cut", "target"):
                level = lv[kind]
                test_level = sym in tests["test_" + kind]
                hit = level_hit(lv["side"], kind, mid, level)
                count = _hit_count(conn, f"{sym}:{kind}:{level}", hit, now)
                need = 2 if (q["spreadPct"] or 0) > THIN_SPREAD_PCT else 1
                if hit and count >= need:
                    word = "cut level" if kind == "cut" else "target"
                    events.append({"kind": kind, "symbol": sym, "level": level, "base": {**base, "level": level, "levelSrc": lv[kind + "_src"], "side": lv["side"], "test": test_level or None},
                                   "key": f"{sym}:{kind}:{level}:{date}" + (":test" if test_level else ""),
                                   "summary": f"{sym} mid {mid:g} hit the {word} {level:g} ({lv[kind + '_src']}); analysis only, no trade."})
                elif hit:
                    warnings.append(f"{sym}: thin quote (spread {q['spreadPct']}%); {kind} hit needs 2 passes in a row")
            if q["dayPct"] is not None and abs(q["dayPct"]) >= MOVE5_PCT and not testing:
                way = "up" if q["dayPct"] > 0 else "down"
                events.append({"kind": "move5", "symbol": sym, "base": base, "key": f"{sym}:move5:{date}:{way}",
                               "summary": f"{sym} is {way} {abs(q['dayPct']):.1f}% on the day (mid {mid:g} vs prior close {q['prevClose']:g})."})
            move, ref_ts = _shock_pct(conn, sym, mid, now)
            if move is not None and abs(move) >= SHOCK_PCT:
                way = "up" if move > 0 else "down"
                events.append({"kind": "shock", "symbol": sym, "base": {**base, "shockPct": move, "windowMin": SHOCK_WINDOW_MIN, "fromSample": ref_ts},
                               "key": f"{sym}:shock:{date}:{way}",
                               "summary": f"{sym} moved {move:+.1f}% inside {SHOCK_WINDOW_MIN} minutes (mid {mid:g})."})
            conn.execute("INSERT OR REPLACE INTO tape_samples VALUES (?,?,?,?)", (now.isoformat(), sym, mid, "E*TRADE quotes"))

        # --- options
        for plan in plans:
            if plan["_shares"] or not plan.get("expiry") or not plan.get("strike"):
                continue
            sym, qty, cost = plan["symbol"], _num(plan.get("qty")) or 1.0, _num(plan.get("cost"))
            label = f"{sym} {str(plan['expiry'])[5:].replace('-', '/')} ${float(plan['strike']):g}{str(plan.get('right', 'C'))[0].upper()}"
            opt = fetch_option(plan, max(5.0, ctx.deadline.remaining() - 10))
            held = {"symbol": sym, "kind": "OPTION", "label": label, "qty": qty, "cost": cost if cost is not None else "MISSING", "option": opt,
                    "asOf": opt.get("asOf") or "MISSING", "source": opt.get("source") or "E*TRADE chains"}
            holdings.append(held)
            mid = opt.get("mid")
            if mid is None:
                missing.append({"symbol": label, "source": "E*TRADE chains", "reason": opt.get("reason", "no mid")})
                continue
            held["valueUsd"] = round(mid * 100 * qty, 2)
            held["vsCostPct"] = round((mid / cost - 1) * 100, 2) if cost else "MISSING"
            usable = in_session and "DELAY" not in str(opt.get("quoteType") or "").upper()
            if not usable:
                held["note"] = "option value shown; no trigger outside the session or on a delayed chain"
                continue
            base = {"label": label, "optionMid": mid, "bid": opt.get("bid"), "ask": opt.get("ask"), "cost": cost, "qty": qty,
                    "valueUsd": held["valueUsd"], "vsCostPct": held["vsCostPct"], "asOf": opt.get("asOf"), "source": "E*TRADE chains"}
            for kind, field, down in (("cut", "ref_option_mid_below", True), ("target", "ref_option_mid_above", False)):
                lvls = _listify(plan.get(field))
                if not lvls:
                    continue
                level = max(lvls) if down else min(lvls)
                hit = mid <= level if down else mid >= level
                count = _hit_count(conn, f"{label}:{kind}:{level}", hit, now)
                if hit and count >= 1:
                    events.append({"kind": kind, "symbol": sym, "base": {**base, "level": level, "levelSrc": f"plan {plan['_file']} {field}"},
                                   "key": f"{label}:{kind}:{level}:{date}",
                                   "summary": f"{label} option mid {mid:g} hit {'floor' if down else 'target'} {level:g} (cost {cost}); analysis only, no trade."})
            move, ref_ts = _shock_pct(conn, label, mid, now)
            if move is not None and abs(move) >= OPT_SHOCK_PCT:
                way = "up" if move > 0 else "down"
                events.append({"kind": "shock", "symbol": sym, "base": {**base, "shockPct": move, "windowMin": SHOCK_WINDOW_MIN, "fromSample": ref_ts},
                               "key": f"{label}:shock:{date}:{way}",
                               "summary": f"{label} option mid moved {move:+.1f}% inside {SHOCK_WINDOW_MIN} minutes (mid {mid:g})."})
            conn.execute("INSERT OR REPLACE INTO tape_samples VALUES (?,?,?,?)", (now.isoformat(), label, mid, "E*TRADE chains"))

        # --- alerts inbox (own fills)
        if args.alerts_file:
            raw = _read_json(args.alerts_file)
            alerts = {"status": "ok", "items": raw if isinstance(raw, list) else (raw or {}).get("alerts") or [], "asOf": output.as_of()}
        else:
            alerts = fetch_alerts(max(5.0, ctx.deadline.remaining() - 5))
        fills = _fills(alerts, conn, now) if alerts["status"] == "ok" else []
        conn.execute("DELETE FROM tape_samples WHERE ts<?", (cutoff,))
        conn.commit()

    wrote: list[str] = []
    for ev in events:
        data = dict(ev["base"])
        if args.no_wake:
            continue
        path = wake.write_wake("tape-watch", ev["kind"], ev["symbol"], ev["summary"], data, ev["key"], now=now, folder=args.wake_dir)
        ev["wake"] = path.name if path else "deduped"
        if path:
            wrote.append(path.name)
        ev.pop("base", None)
    if args.no_wake:
        for ev in events:
            ev.pop("base", None)
    data = {
        "asOf": output.as_of(), "session": session, "source": "E*TRADE quotes + chains",
        "counts": {"held": len(symbols), "plans": len(plans), "events": len(events), "wakeFiles": len(wrote)},
        "holdings": holdings, "events": events, "wake": wrote,
        "alerts": {"status": alerts["status"], "reason": alerts.get("reason"), "newFills": fills},
        "trades": 0,
    }
    return Result(data, warnings=warnings, missing=missing)
