"""`ledger ACTION`: the call ledger (lane v2-L9). Local SQLite file `var/ledger.sqlite` (env WODEN_LEDGER_DB).

Actions:
- `sync`: read the broker (woden-etrade transactions + portfolio, read only), load history once, rebuild trades, link calls,
  keep only real current holdings (a ledger-open trade the broker does not hold becomes `not_held`), store today's account mark with --mark.
- `history-load`: load the 7 past trades, the PLAY/PRESENTED plays and the account marks of woden.db (marked pre-rebuild).
- `call-add`: store one call (taken or not). Untaken calls are paper trades. Cut level and target are stock levels, also for options.
- `calls`, `trades`: list rows.
- `exit-set`: set reason, Woden's call, cut level or target on an exit row. `hold-log`: log a hold past the cut level.
- `follow`: store the close 5, 10 and 20 sessions after each exit (daily bars, cached).
- `lesson-add`: store one lesson (at most 3 a week; Woden writes them).
No action places a trade.
"""

import json
from .. import config, market, output
from ..core import Context, Result
from ..errors import Unavailable, UsageError
from ..ledger import MISSING, broker, calls as calls_mod, db, exits as exits_mod, fills as fills_mod, history, review, trades as trades_mod
from ..ledger.prices import Closes, ctx_loader

NAME = "ledger"
HELP = "Call ledger: calls (taken or not), broker trades, exits with the 5/10/20-session follow. Read only."
DEFAULT_TIMEOUT = 150.0
ACTIONS = ("sync", "history-load", "call-add", "calls", "trades", "exit-set", "hold-log", "follow", "lesson-add", "show")
DEFAULT_SINCE = "2026-10-01"
ACCOUNT_SETTING = "ETRADE_ACCOUNT"


def add_arguments(parser) -> None:
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--account", help="last 4 digits of the broker account (or setting ETRADE_ACCOUNT)")
    parser.add_argument("--since", default=DEFAULT_SINCE, help="sync: first transaction date YYYY-MM-DD (default %(default)s)")
    parser.add_argument("--woden-db", default=history.WODEN_DB, dest="woden_db")
    parser.add_argument("--no-history", action="store_true", help="sync: do not load woden.db history")
    parser.add_argument("--tx-file", help="sync: read transactions from this `woden-etrade transactions` JSON file instead of the broker")
    parser.add_argument("--pf-file", help="sync: read the portfolio from this `woden-etrade portfolio` JSON file instead of the broker")
    parser.add_argument("--mark", action="store_true", help="sync: store today's account value as the account mark (only after the close)")
    parser.add_argument("--offline", action="store_true", help="follow: use stored bars only, no network")
    parser.add_argument("--symbol")
    parser.add_argument("--side", choices=sorted(calls_mod.SIDES))
    parser.add_argument("--vehicle", choices=calls_mod.VEHICLES)
    parser.add_argument("--contract")
    parser.add_argument("--horizon")
    parser.add_argument("--conviction")
    parser.add_argument("--setup")
    parser.add_argument("--bucket", choices=calls_mod.BUCKETS)
    for name in ("entry-lo", "entry-hi", "entry-px", "target", "target2", "cut", "size-usd", "under-px", "cut-level", "target-level", "qty", "delta"):
        parser.add_argument(f"--{name}", type=float)
    parser.add_argument("--entry-plan", choices=calls_mod.ENTRY_PLANS, default="one")
    parser.add_argument("--thesis")
    parser.add_argument("--thesis-breaks")
    parser.add_argument("--expires")
    parser.add_argument("--ref", help="call-add: a unique text; the same ref twice stores one call")
    parser.add_argument("--made-date", help="call-add: YYYY-MM-DD (default today, CT)")
    parser.add_argument("--exit-id", type=int)
    parser.add_argument("--reason", choices=exits_mod.REASONS)
    parser.add_argument("--woden-call", help="exit-set, hold-log: Woden's call at that moment")
    parser.add_argument("--date", help="hold-log: YYYY-MM-DD")
    parser.add_argument("--week", help="lesson-add: ISO week like 2026-W47 (default this week)")
    parser.add_argument("--text", help="lesson-add: the lesson")
    parser.add_argument("--plays", help="lesson-add: the plays it is tied to, by name")
    parser.add_argument("--status", help="trades: open, closed or not_held")
    parser.add_argument("--only-untaken", action="store_true", help="calls: untaken (paper) calls only")


def _need(args, *names) -> None:
    missing = [n for n in names if getattr(args, n.replace("-", "_"), None) in (None, "")]
    if missing:
        raise UsageError("this action needs " + ", ".join("--" + n for n in missing))


def _account(args) -> str:
    account = args.account or config.setting(ACCOUNT_SETTING)
    if not account or not account.isdigit() or len(account) != 4:
        raise UsageError("give --account with the last 4 digits of the broker account")
    return account


def _rows(conn, sql: str, params=(), key="id") -> list[dict]:
    keys = (key,) if isinstance(key, str) else key
    return sorted((dict(r) for r in conn.execute(sql, params)), key=lambda r: tuple(("" if r[k] is None else r[k]) for k in keys))


def _read_json_file(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            body = json.load(handle)
    except (OSError, ValueError):
        raise UsageError("cannot read that JSON file") from None
    return body.get("data", body) if isinstance(body, dict) else {}


def _sync(args, ctx: Context, conn) -> Result:
    warnings: list[str] = []
    missing: list = []
    out: dict = {"asOf": output.as_of()}
    if not args.no_history:
        try:
            out["history"] = history.load_history(conn, history.read_history(args.woden_db))
        except FileNotFoundError:
            warnings.append("woden.db not found: history not loaded")
        except Exception as error:  # a locked or odd woden.db must not stop the broker sync
            warnings.append(f"woden.db history not loaded ({type(error).__name__})")
    if args.tx_file:
        txs, tx_asof = _read_json_file(args.tx_file).get("transactions") or [], output.as_of()
    else:
        try:
            txs, tx_asof = broker.transactions(_account(args), args.since, max(10.0, ctx.deadline.remaining() / 2 - 5))
        except broker.BrokerError as error:
            raise Unavailable(f"broker transactions not read: {error.reason}") from None
    new_fills, new_flows, notes = fills_mod.parse_transactions(txs)
    added_f, added_c = fills_mod.store_fills(conn, new_fills, new_flows)
    warnings += notes
    out["transactions"] = {"read": len(txs), "fills": len(new_fills), "new_fills": added_f, "flows": len(new_flows), "new_flows": added_c,
                           "asOf": tx_asof, "source": "woden-etrade transactions"}
    history.mark_superseded(conn)
    out["rebuild"] = trades_mod.rebuild(conn)
    totals = None
    try:
        if args.pf_file:
            pf, pf_asof = _read_json_file(args.pf_file), output.as_of()
        else:
            pf, pf_asof = broker.portfolio(_account(args), max(10.0, ctx.deadline.remaining() - 10))
        out["portfolio"] = trades_mod.apply_portfolio(conn, pf.get("positions") or [], pf_asof)
        warnings += out["portfolio"].pop("warnings")
        totals = pf.get("totals") or {}
    except (broker.BrokerError, UsageError) as error:
        reason = error.reason
        warnings.append(f"portfolio not read ({reason}): held status and marks not refreshed; the stale check did not run")
        missing.append("portfolio")
    out["links"] = trades_mod.link_calls(conn)
    if args.mark:
        out["mark"] = _store_mark(conn, totals, warnings)
    open_rows = _rows(conn, "SELECT id, ikey, qty_open, avg_px, cost, mark_value, mark_asof FROM trades WHERE status = 'open'", key="id")
    out["open_positions"] = open_rows
    out["not_held"] = _rows(conn, "SELECT id, ikey, note FROM trades WHERE status = 'not_held'", key="id")
    conn.commit()
    return Result(out, warnings, missing)


def _store_mark(conn, totals, warnings) -> dict:
    now = output.now_ny()
    if totals is None or totals.get("totalMarketValue") is None or totals.get("cashBalance") is None:
        warnings.append("account mark not stored: the portfolio totals are MISSING")
        return {"stored": False, "why": "no portfolio totals"}
    if market.is_open(now):
        warnings.append("account mark not stored: the market is open (a mark is an end-of-day value)")
        return {"stored": False, "why": "market open"}
    session = market.last_close_before(now).date().isoformat()  # evening or pre-market: the last finished session
    value = round(float(totals["totalMarketValue"]) + float(totals["cashBalance"]), 2)
    conn.execute("INSERT OR REPLACE INTO account_marks(date,value,source,asof) VALUES(?,?,?,?)",
                 (session, value, "woden-etrade portfolio totals (market value + cash)", output.as_of()))
    return {"stored": True, "date": session, "value": value}


def _call_add(args, conn) -> Result:
    _need(args, "symbol", "side", "vehicle")
    try:
        call_id, warnings = calls_mod.add_call(
            conn, args.symbol, args.side, args.vehicle, made_date=args.made_date, contract=args.contract, horizon=args.horizon,
            conviction=args.conviction, setup=args.setup, bucket=args.bucket, entry_lo=args.entry_lo, entry_hi=args.entry_hi,
            entry_px=args.entry_px, target=args.target, target2=args.target2, cut=args.cut, size_usd=args.size_usd,
            entry_plan=args.entry_plan, thesis=args.thesis, thesis_breaks=args.thesis_breaks, expires_date=args.expires, ref=args.ref)
    except ValueError as error:
        raise UsageError(str(error)) from None
    links = trades_mod.link_calls(conn)
    conn.commit()
    row = conn.execute("SELECT id, symbol, side, vehicle, made_date, entry_px, target, cut, size_usd, entry_plan, taken, trade_id FROM calls WHERE id = ?", (call_id,)).fetchone()
    return Result({"call": dict(row), "status": "taken" if row["taken"] else "untaken (paper trade)", "links": links}, warnings)


def _calls(args, conn) -> Result:
    sql = "SELECT * FROM calls" + (" WHERE taken = 0" if args.only_untaken else "")
    rows = _rows(conn, sql, key=("made_date", "id"))
    return Result({"count": len(rows), "calls": rows})


def _trades(args, conn) -> Result:
    rows = _rows(conn, "SELECT * FROM trades" + (" WHERE status = ?" if args.status else ""), (args.status,) if args.status else (), key=("entry_date", "id"))
    for r in rows:
        r["events"] = _rows(conn, "SELECT seq, date, kind, qty, price FROM trade_events WHERE trade_id = ?", (r["id"],), key="seq")
    return Result({"count": len(rows), "trades": rows})


def _follow(args, ctx, conn) -> Result:
    prices = Closes(ctx_loader(ctx, args.offline), source="daily bars")
    # load bars for exit symbols only
    for sym in {r["symbol"] for r in conn.execute("SELECT t.symbol FROM exits x JOIN trades t ON t.id = x.trade_id")}:
        prices.bars(sym)
    out = exits_mod.run_follow(conn, prices)
    conn.commit()
    return Result({**out, "exits": len(exits_mod.exit_rows(conn))}, [f"{k}: {v}" for k, v in prices.failed.items()])


def run(args, ctx: Context) -> Result:
    conn = db.connect()
    try:
        action = args.action
        if action == "sync":
            return _sync(args, ctx, conn)
        if action == "history-load":
            try:
                out = history.load_history(conn, history.read_history(args.woden_db))
            except FileNotFoundError:
                raise Unavailable("woden.db not found") from None
            out["rebuild"] = trades_mod.rebuild(conn)
            out["links"] = trades_mod.link_calls(conn)
            conn.commit()
            return Result(out)
        if action == "call-add":
            return _call_add(args, conn)
        if action == "calls":
            return _calls(args, conn)
        if action == "trades":
            return _trades(args, conn)
        if action == "follow":
            return _follow(args, ctx, conn)
        if action == "exit-set":
            _need(args, "exit-id")
            try:
                found = exits_mod.set_exit(conn, args.exit_id, args.reason, args.woden_call, args.cut_level, args.target_level, args.delta)
            except ValueError as error:
                raise UsageError(str(error)) from None
            if not found:
                raise UsageError("no exit with that id")
            conn.commit()
            return Result({"exit_id": args.exit_id, "updated": True})
        if action == "hold-log":
            _need(args, "symbol", "date", "under-px", "cut-level", "woden-call")
            try:
                exit_id = exits_mod.log_hold_past_cut(conn, args.symbol, args.date, args.under_px, args.cut_level, args.woden_call, args.qty)
            except ValueError as error:
                raise UsageError(str(error)) from None
            conn.commit()
            return Result({"exit_id": exit_id, "kind": "held_past_cut"})
        if action == "lesson-add":
            _need(args, "text")
            week = args.week or review.week_label(output.iso_ct(ctx.now())[:10])
            try:
                lesson_id = review.add_lesson(conn, week, args.text, args.plays, output.iso_ct(ctx.now()))
            except ValueError as error:
                raise UsageError(str(error)) from None
            conn.commit()
            return Result({"lesson_id": lesson_id, "week": week})
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("fills", "trades", "calls", "exits", "follows", "account_marks", "lessons")}
        return Result({"counts": counts, "db": str(db.db_path()), "missing_word": MISSING})
    finally:
        conn.close()
