"""Exits: the reason log, the 5/10/20-session follow and the cut review verdicts (design 4.3 and 5.2).

An exit row exists for each cut, each close and each hold past the cut level (`held_past_cut`, logged by hand).
The follow reads the daily close of the underlying stock 5, 10 and 20 sessions after the exit date.
For an option the follow uses the stock (decision 3: the thesis and the cut are on the stock). Option dollars need the
delta of the contract at the exit: `exit-set --delta` stores it, and then dollars = stock move x quantity x 100 x delta.
With no delta, `dollars` is MISSING and `stock_move_dollars` (stock move x 100 per contract, delta 1) is shown on its own:
it is an upper bound, not a result. Shares are exact.

Verdict on an exit (move = direction x (close after - stock price at exit), times quantity):
- cut family (reason cut, thesis, time, his_choice, unknown): move < 0 -> `saved` (dollars saved).
  move > 0 and the stock is back at or past the entry (or past the target) -> `missed` (dollars missed).
  move > 0 but under the entry -> `rebound` (partial; dollars shown).
- target: move > 0 -> `kept_going`; else `sale_right`.
- held_past_cut: move > 0 -> `hold_paid`; else `hold_cost`.
"""

import sqlite3

from .. import clock
from . import MISSING
from .prices import Closes

FOLLOW_SESSIONS = (5, 10, 20)
REASONS = ("cut", "target", "thesis", "time", "his_choice", "unknown")
CUT_FAMILY = {"cut", "thesis", "time", "his_choice", "unknown"}


def log_hold_past_cut(conn: sqlite3.Connection, symbol: str, day: str, under_px: float, cut_level: float,
                      woden_call: str, qty: float | None = None) -> int:
    """Log a hold past the cut level on the open trade of `symbol` (the largest open trade). Return the exit id."""
    open_trades = conn.execute("SELECT * FROM trades WHERE symbol = ? AND status = 'open'", (symbol.upper(),)).fetchall()
    if not open_trades:
        raise ValueError(f"no open trade for {symbol}")
    trade = max(open_trades, key=lambda t: t["qty_open"] * t["mult"])
    use_qty = qty if qty is not None else trade["qty_open"]
    cur = conn.execute(
        "INSERT OR REPLACE INTO exits(trade_id,exit_date,kind,qty,exit_px,under_px,under_source,reason,woden_call,cut_level,logged_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (trade["id"], day, "held_past_cut", use_qty, None, under_px, "logged by hand", "cut", woden_call, cut_level,
         clock.now().isoformat(timespec="seconds")))
    return cur.lastrowid


def set_exit(conn: sqlite3.Connection, exit_id: int, reason: str | None = None, woden_call: str | None = None,
             cut_level: float | None = None, target_level: float | None = None, delta: float | None = None) -> bool:
    if reason is not None and reason not in REASONS:
        raise ValueError(f"reason must be one of {', '.join(REASONS)}")
    row = conn.execute("SELECT 1 FROM exits WHERE id = ?", (exit_id,)).fetchone()
    if row is None:
        return False
    for col, val in (("reason", reason), ("woden_call", woden_call), ("cut_level", cut_level), ("target_level", target_level), ("delta", delta)):
        if val is not None:
            conn.execute(f"UPDATE exits SET {col} = ? WHERE id = ?", (val, exit_id))
    return True


def fill_levels(conn: sqlite3.Connection, prices: Closes) -> int:
    """Fill the stock price at exit (`under_px`), at entry (`under_entry`) and the call's cut/target for each exit."""
    n = 0
    for e in conn.execute("SELECT x.*, t.symbol, t.kind, t.avg_px, t.entry_date, t.call_id, t.pnl_known FROM exits x JOIN trades t ON t.id = x.trade_id").fetchall():
        sets: dict = {}
        if e["under_px"] is None:
            if _is_shares(conn, e["trade_id"]) and e["exit_px"] is not None:
                sets["under_px"], sets["under_source"] = e["exit_px"], "broker fill price"
            else:
                got = prices.close_on(e["symbol"], e["exit_date"])
                if got:
                    sets["under_px"], sets["under_source"] = round(got[0], 4), f"daily close {got[1]}"
        if e["under_entry"] is None:
            if _is_shares(conn, e["trade_id"]) and e["avg_px"] is not None:
                sets["under_entry"] = e["avg_px"]
            elif e["entry_date"] and e["pnl_known"]:  # an orphan trade has no known entry date
                got = prices.close_on(e["symbol"], e["entry_date"])
                if got:
                    sets["under_entry"] = round(got[0], 4)
            if "under_entry" not in sets and e["call_id"]:
                c = conn.execute("SELECT entry_px FROM calls WHERE id = ?", (e["call_id"],)).fetchone()
                if c and c["entry_px"] is not None:
                    sets["under_entry"] = c["entry_px"]
        if e["call_id"] and (e["cut_level"] is None or e["target_level"] is None):
            c = conn.execute("SELECT cut, target FROM calls WHERE id = ?", (e["call_id"],)).fetchone()
            if c:
                if e["cut_level"] is None and c["cut"] is not None:
                    sets["cut_level"] = c["cut"]
                if e["target_level"] is None and c["target"] is not None:
                    sets["target_level"] = c["target"]
        if sets:
            conn.execute(f"UPDATE exits SET {','.join(k + '=?' for k in sets)} WHERE id = ?", (*sets.values(), e["id"]))
            n += 1
    return n


def _is_shares(conn, trade_id: int) -> bool:
    row = conn.execute("SELECT kind FROM trades WHERE id = ?", (trade_id,)).fetchone()
    return bool(row) and row["kind"] == "EQ"


def run_follow(conn: sqlite3.Connection, prices: Closes) -> dict:
    """Store the close 5, 10 and 20 sessions after each exit date, for each session already finished."""
    fill_levels(conn, prices)
    stored = pending = 0
    asof = clock.now().isoformat(timespec="seconds")
    for e in conn.execute("SELECT x.id, x.exit_date, t.symbol FROM exits x JOIN trades t ON t.id = x.trade_id").fetchall():
        later = prices.after(e["symbol"], e["exit_date"])
        for n in FOLLOW_SESSIONS:
            if len(later) >= n:
                bar = later[n - 1]
                cur = conn.execute("INSERT OR REPLACE INTO follows(exit_id,n,session_date,close,source,asof) VALUES(?,?,?,?,?,?)",
                                   (e["id"], n, bar["date"], round(bar["close"], 4), f"{prices.source} close", asof))
                stored += cur.rowcount
            else:
                pending += 1
    return {"stored": stored, "pending": pending, "failed": dict(prices.failed)}


def verdict(row: dict, close_after: float) -> dict:
    """One verdict for one exit and one follow close. `row` has the exit and its trade (direction, mult, kind)."""
    direction = row["direction"]
    if direction == 0 or row.get("under_px") is None:
        return {"verdict": MISSING, "dollars": MISSING, "why": "no direction (spread) or no stock price at exit"}
    is_option = row["kind"] == "OPTN"
    move = direction * (close_after - row["under_px"])
    stock_dollars = round(abs(move) * row["qty"] * (row["mult"] if is_option else 1), 2)
    extra: dict = {"stock_move_pct": round(move / row["under_px"] * 100, 2)}
    if not is_option:
        dollars = stock_dollars
    elif row.get("delta") is not None:
        dollars = round(stock_dollars * abs(row["delta"]), 2)
    else:
        dollars = MISSING
        extra["stock_move_dollars"] = stock_dollars
    entry, target = row.get("under_entry"), row.get("target_level")
    if row["exit_kind"] == "held_past_cut":
        name = "hold_paid" if move > 0 else "hold_cost"
    elif row["reason"] == "target":
        name = "kept_going" if move > 0 else "sale_right"
    elif move < 0:
        name = "saved"
    elif move == 0:
        name = "flat"
    else:
        back_to_entry = entry is not None and direction * (close_after - entry) >= 0
        reached_target = target is not None and direction * (close_after - target) >= 0
        name = "missed" if back_to_entry or reached_target else "rebound"
        if name == "rebound":
            extra["why"] = "back up but under the entry" if entry is not None else "entry price MISSING"
    return {"verdict": name, "dollars": dollars, **extra}


def exit_rows(conn: sqlite3.Connection) -> list[dict]:
    """Each exit with its trade fields, its follows and its verdicts. Stale (`not_held`) trades are left out."""
    out = []
    q = ("SELECT x.id AS exit_id, x.kind AS exit_kind, x.exit_date, x.qty, x.exit_px, x.under_px, x.under_entry, x.under_source, "
         "x.reason, x.woden_call, x.cut_level, x.target_level, x.delta, t.id AS trade_id, t.symbol, t.ikey, t.kind, t.direction, t.mult "
         "FROM exits x JOIN trades t ON t.id = x.trade_id WHERE t.status != 'not_held'")
    for r in sorted(conn.execute(q).fetchall(), key=lambda r: (r["exit_date"], r["exit_id"])):
        row = dict(r)
        if row["kind"] == "EQ":
            basis = "shares"
        elif row["kind"] == "OPTN":
            basis = "option: stock move x 100 x delta" if row["delta"] is not None else "option: no delta, dollars MISSING"
        else:
            basis = "spread: no single direction, not scored"
        follows = {f["n"]: f for f in conn.execute("SELECT * FROM follows WHERE exit_id = ?", (row["exit_id"],))}
        row["basis"] = basis
        row["follow"] = {}
        for n in FOLLOW_SESSIONS:
            f = follows.get(n)
            if f is None:
                row["follow"][str(n)] = {"status": "pending"}
            else:
                v = verdict(row, f["close"])
                row["follow"][str(n)] = {"status": "done", "session_date": f["session_date"], "close": f["close"], "source": f["source"], **v}
        out.append(row)
    return out
