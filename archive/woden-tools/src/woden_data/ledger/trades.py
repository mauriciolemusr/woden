"""Build trades from fills, reconcile with the broker portfolio, link calls.

A trade is one position from flat to flat. First buy = `open`. More buys while open = `add`. A sell that leaves shares or
contracts = `cut`. A sell to zero = `close`. This is the owner's default entry plan (decision 2): one buy, then add, cut or close.
P&L is cash based: proceeds minus cost, both net of fees (the broker `amount`). An open trade has no P&L here: its
value is the broker mark. A sell with no open buy in the ledger (the buy came before the history starts) is an `orphan`
trade: P&L is MISSING (`pnl_known = 0`), never 0.
"""

import json
import sqlite3
from datetime import date as _date
from datetime import datetime, timezone

from .. import clock
from .db import get_meta, set_meta
from .fills import NY, OPTION_MULT, key_from_history_contract, key_from_osi, option_key, parse_option_key

EPS = 1e-9
LINK_WINDOW_DAYS = 10


def _direction(kind: str, right: str | None) -> int:
    if kind == "EQ":
        return 1
    if kind == "OPTN":
        return 1 if right == "C" else -1
    return 0


def build(fills: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (trades, exits) as plain dicts. `fills` are the non-superseded rows."""
    trades: list[dict] = []
    exits: list[dict] = []
    by_key: dict[str, list[dict]] = {}
    for f in sorted(fills, key=lambda r: (r["ts"], r["txn_id"])):
        by_key.setdefault(f["ikey"], []).append(f)
    for ikey, rows in by_key.items():
        opt = parse_option_key(ikey)
        first = rows[0]
        base = {
            "ikey": ikey, "symbol": first["symbol"], "kind": first["kind"], "right": opt["right"] if opt else None,
            "strike": opt["strike"] if opt else None, "expiry": opt["expiry"] if opt else None, "mult": first["mult"],
        }
        base["direction"] = _direction(base["kind"], base["right"])
        cur = None
        orphan = None
        for f in rows:
            amount = f["amount"]
            if f["action"] == "buy":
                if cur is None:
                    cur = dict(base, status="open", qty_open=0.0, qty_bought=0.0, cost=0.0, proceeds=0.0, px_sum=0.0,
                               entry_date=f["date"], exit_date=None, exit_px=None, origins=set(), events=[], pnl_known=1, note=None)
                    trades.append(cur)
                    kind = "open"
                else:
                    kind = "add"
                cur["qty_open"] += f["qty"]
                cur["qty_bought"] += f["qty"]
                cur["cost"] += -amount
                cur["px_sum"] += (f["price"] or 0.0) * f["qty"]
                cur["origins"].add(f["origin"])
                cur["events"].append({"date": f["date"], "kind": kind, "qty": f["qty"], "price": f["price"], "txn_id": f["txn_id"]})
                continue
            if cur is None or cur["qty_open"] <= EPS:
                prev = orphan
                if prev is not None and prev["exit_date"] == f["date"]:  # several sells of one day with no known buy: one orphan row
                    prev["proceeds"] += amount
                    prev["events"].append({"date": f["date"], "kind": "close", "qty": f["qty"], "price": f["price"], "txn_id": f["txn_id"]})
                    prev["note"] = prev["note"].replace("orphan sell:", "orphan sells:")
                    prev["orphan_qty"] += f["qty"]
                    for x in exits:
                        if x["trade"] is prev:
                            x["qty"] += f["qty"]
                    continue
                t = dict(base, status="closed", qty_open=0.0, qty_bought=0.0, cost=None, proceeds=amount, px_sum=0.0,
                         entry_date=f["date"], exit_date=f["date"], exit_px=f["price"], origins={f["origin"]}, pnl_known=0,
                         note="orphan sell: the buy is before the ledger history; entry and P&L are MISSING",
                         events=[{"date": f["date"], "kind": "close", "qty": f["qty"], "price": f["price"], "txn_id": f["txn_id"]}])
                t["orphan_qty"] = f["qty"]
                trades.append(t)
                orphan = t
                exits.append({"trade": t, "date": f["date"], "kind": "close", "qty": f["qty"], "px": f["price"]})
                continue
            sell_q = min(f["qty"], cur["qty_open"])
            cur["proceeds"] += amount * (sell_q / f["qty"]) if f["qty"] > EPS else amount
            cur["qty_open"] -= sell_q
            cur["origins"].add(f["origin"])
            kind = "close" if cur["qty_open"] <= EPS else "cut"
            cur["events"].append({"date": f["date"], "kind": kind, "qty": sell_q, "price": f["price"], "txn_id": f["txn_id"]})
            exits.append({"trade": cur, "date": f["date"], "kind": kind, "qty": sell_q, "px": f["price"]})
            if f["qty"] - sell_q > EPS:
                cur["note"] = f"sold {f['qty'] - sell_q:g} more than the ledger held (a buy before the history?)"
            if kind == "close":
                cur["status"], cur["qty_open"] = "closed", 0.0
                cur["exit_date"], cur["exit_px"] = f["date"], f["price"]
                cur = None
    for t in trades:
        if t["pnl_known"] and t["status"] == "closed" and t["cost"]:
            t["cost"] = round(t["cost"], 2)
            t["pnl"] = round(t["proceeds"] - t["cost"], 2)
            t["pnl_pct"] = round(t["pnl"] / t["cost"] * 100, 2)
        else:
            t["pnl"] = t["pnl_pct"] = None
        t["avg_px"] = round(t["px_sum"] / t["qty_bought"], 4) if t["qty_bought"] > EPS else None
        origins = sorted(t["origins"])
        t["origin"] = "+".join(origins) if origins else "broker"
    return trades, exits


def rebuild(conn: sqlite3.Connection) -> dict:
    """Rebuild trades and exit rows from the fills. Trade ids stay stable (key: instrument, entry date, sequence)."""
    rows = [dict(r) for r in conn.execute("SELECT * FROM fills WHERE superseded = 0")]
    trades, exits = build(rows)
    existing: dict[tuple, list[int]] = {}
    for r in sorted(conn.execute("SELECT id, ikey, entry_date FROM trades").fetchall(), key=lambda r: r["id"]):
        existing.setdefault((r["ikey"], r["entry_date"]), []).append(r["id"])
    seen_count: dict[tuple, int] = {}
    keep: set[int] = set()
    for t in trades:
        key = (t["ikey"], t["entry_date"])
        n = seen_count.get(key, 0)
        seen_count[key] = n + 1
        ids = existing.get(key, [])
        values = {
            "ikey": t["ikey"], "symbol": t["symbol"], "kind": t["kind"], "right": t["right"], "strike": t["strike"],
            "expiry": t["expiry"], "direction": t["direction"], "mult": t["mult"], "status": t["status"],
            "qty_open": t["qty_open"], "qty_bought": t["qty_bought"], "avg_px": t["avg_px"], "cost": t["cost"],
            "proceeds": t["proceeds"], "pnl": t["pnl"], "pnl_pct": t["pnl_pct"], "pnl_known": t["pnl_known"],
            "entry_date": t["entry_date"], "exit_date": t["exit_date"], "exit_px": t["exit_px"], "origin": t["origin"], "note": t["note"],
        }
        if n < len(ids):
            tid = ids[n]
            sets = ",".join(f"{k}=:{k}" for k in values)
            conn.execute(f"UPDATE trades SET {sets} WHERE id=:id", dict(values, id=tid))
        else:
            tid = conn.execute(f"INSERT INTO trades({','.join(values)}) VALUES({','.join(':' + k for k in values)})", values).lastrowid
        t["id"] = tid
        keep.add(tid)
        conn.execute("DELETE FROM trade_events WHERE trade_id = ?", (tid,))
        for seq, e in enumerate(t["events"]):
            conn.execute("INSERT INTO trade_events VALUES(?,?,?,?,?,?,?)", (tid, seq, e["date"], e["kind"], e["qty"], e["price"], e["txn_id"]))
    stale = [r["id"] for r in conn.execute("SELECT id FROM trades") if r["id"] not in keep]
    for tid in stale:
        conn.execute("DELETE FROM trade_events WHERE trade_id = ?", (tid,))
        conn.execute("DELETE FROM follows WHERE exit_id IN (SELECT id FROM exits WHERE trade_id = ?)", (tid,))
        conn.execute("DELETE FROM exits WHERE trade_id = ?", (tid,))
        conn.execute("DELETE FROM trades WHERE id = ?", (tid,))
    keys = {(e["trade"]["id"], e["date"], e["kind"], e["qty"]) for e in exits}
    for x in conn.execute("SELECT id, trade_id, exit_date, kind, qty FROM exits WHERE kind != 'held_past_cut'").fetchall():
        if (x["trade_id"], x["exit_date"], x["kind"], x["qty"]) not in keys:
            conn.execute("DELETE FROM follows WHERE exit_id = ?", (x["id"],))
            conn.execute("DELETE FROM exits WHERE id = ?", (x["id"],))
    logged = clock.now().isoformat(timespec="seconds")
    n_exits = 0
    for e in exits:
        cur = conn.execute(
            "INSERT OR IGNORE INTO exits(trade_id,exit_date,kind,qty,exit_px,logged_at) VALUES(?,?,?,?,?,?)",
            (e["trade"]["id"], e["date"], e["kind"], e["qty"], e["px"], logged))
        n_exits += cur.rowcount
    apply_held(conn)
    return {"trades": len(trades), "removed": len(stale), "new_exits": n_exits}


# ---- broker portfolio: only real current holdings ----------------------------------------------------------------------

def position_key(p: dict) -> str | None:
    """Instrument key of one E*TRADE portfolio position."""
    product = p.get("Product") if isinstance(p.get("Product"), dict) else {}
    sec = str(product.get("securityType") or "").upper()
    if sec == "OPTN":
        key = key_from_osi(str(p.get("osiKey") or ""))
        if key:
            return key
        try:
            y = int(product["expiryYear"])
            expiry = f"{y if y > 99 else 2000 + y}-{int(product['expiryMonth']):02d}-{int(product['expiryDay']):02d}"
            return option_key(str(product["symbol"]).upper(), expiry, str(product.get("callPut"))[:1], float(product["strikePrice"]))
        except (KeyError, TypeError, ValueError):
            return None
    symbol = str(product.get("symbol") or p.get("symbolDescription") or "").upper()
    return symbol or None


def apply_portfolio(conn: sqlite3.Connection, positions: list[dict], asof: str, source: str = "woden-etrade portfolio") -> dict:
    """Make the ledger match the broker. Add a buy for a held position the fills do not show. Mark an open trade the
    broker does not hold as `not_held`. Store marks (value, price). Return {'added', 'held', 'warnings'}."""
    warnings: list[str] = []
    held: dict[str, dict] = {}
    added = 0
    for p in positions:
        key = position_key(p)
        if not key:
            warnings.append("a portfolio position has no readable instrument key; skipped")
            continue
        if str(p.get("positionType") or "LONG").upper() != "LONG":
            warnings.append(f"{key}: short position in a long-only ledger; skipped")
            continue
        product = p.get("Product") if isinstance(p.get("Product"), dict) else {}
        sec = str(product.get("securityType") or "").upper()
        mult = OPTION_MULT if sec == "OPTN" else 1
        qty = float(p.get("quantity") or 0)
        held[key] = {"qty": qty, "value": p.get("marketValue"), "mult": mult}
        if conn.execute("SELECT 1 FROM trades WHERE ikey = ? AND status IN ('open', 'not_held')", (key,)).fetchone() is None:
            ms = p.get("dateAcquired")
            day = datetime.fromtimestamp(ms / 1000.0, timezone.utc).astimezone(NY).date().isoformat() if ms else asof[:10]
            price = float(p.get("pricePaid") or 0)
            cost = float(p.get("totalCost") or price * qty * mult)
            conn.execute(
                "INSERT OR IGNORE INTO fills(txn_id,date,ts,symbol,kind,ikey,action,qty,price,fee,amount,mult,origin,descr,superseded) "
                "VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,0)",
                (f"pf-{p.get('positionId')}", day, int(ms or 0), key.split(" ")[0], sec if sec in ("EQ", "OPTN") else "EQ", key,
                 "buy", qty, price, -cost, mult, "broker-portfolio", "held position missing from fills"))
            added += 1
            warnings.append(f"{key}: held at the broker but no buy in the fills; added from the portfolio (cost {price:g})")
    set_meta(conn, "held", json.dumps({"asof": asof, "source": source, "positions": held}))
    rebuild(conn)
    return {"added": added, "held": len(held), "warnings": warnings}


def apply_held(conn: sqlite3.Connection) -> int:
    """Apply the stored broker snapshot to the open trades. Return the count marked `not_held`."""
    raw = get_meta(conn, "held")
    if not raw:
        return 0
    snap = json.loads(raw)
    positions = snap["positions"]
    stale = 0
    for r in conn.execute("SELECT id, ikey, qty_open, status FROM trades WHERE status IN ('open', 'not_held')").fetchall():
        pos = positions.get(r["ikey"])
        if pos is None:
            conn.execute("UPDATE trades SET status='not_held', mark_px=NULL, mark_value=NULL, note=? WHERE id=?",
                         (f"not in the broker portfolio at {snap['asof']}: stale, left out of the review", r["id"]))
            stale += 1
            continue
        qty, value = pos["qty"], pos.get("value")
        px = round(value / (qty * pos["mult"]), 4) if value is not None and qty else None
        note = None
        if r["status"] == "open" and abs(qty - r["qty_open"]) > EPS:
            note = f"fills show {r['qty_open']:g}, the broker holds {qty:g}: broker quantity used"
        conn.execute("UPDATE trades SET status='open', qty_open=?, mark_px=?, mark_value=?, mark_asof=?, mark_source=?, "
                     "note=COALESCE(?, CASE WHEN status='not_held' THEN NULL ELSE note END) WHERE id=?",
                     (qty, px, value, snap["asof"], snap["source"], note, r["id"]))
    return stale


# ---- calls <-> trades ----------------------------------------------------------------------------------------------------

def link_calls(conn: sqlite3.Connection) -> dict:
    """A call is taken when a trade of the same name and vehicle opens on or after the call date, within 10 days.
    Each trade belongs to one call (the earliest). A call with no trade is untaken = a paper trade (owner decision 1)."""
    conn.execute("UPDATE calls SET taken = 0, trade_id = NULL")
    conn.execute("UPDATE trades SET call_id = NULL")
    claimed: set[int] = set()
    n = 0
    for c in sorted(conn.execute("SELECT * FROM calls").fetchall(), key=lambda r: (r["made_date"], r["id"])):
        made = _date.fromisoformat(c["made_date"])
        want_right = {"call": "C", "put": "P"}.get(c["side"])
        exact = key_from_history_contract(c["contract"])[0] if c["contract"] else None
        best = None
        symbol_trades = conn.execute("SELECT * FROM trades WHERE symbol = ? AND entry_date IS NOT NULL", (c["symbol"],)).fetchall()
        for t in sorted(symbol_trades, key=lambda r: (r["entry_date"], r["id"])):
            if t["id"] in claimed or t["pnl_known"] == 0 and t["cost"] is None:
                continue
            gap = (_date.fromisoformat(t["entry_date"]) - made).days
            if gap < 0 or gap > LINK_WINDOW_DAYS:
                continue
            if exact and t["ikey"] == exact:
                best = t
                break
            if c["vehicle"] == "shares" and t["kind"] != "EQ":
                continue
            if c["vehicle"] == "option" and (t["kind"] == "EQ" or (want_right and t["right"] and t["right"] != want_right)):
                continue
            if best is None:
                best = t
        if best is not None:
            claimed.add(best["id"])
            conn.execute("UPDATE calls SET taken = 1, trade_id = ? WHERE id = ?", (best["id"], c["id"]))
            conn.execute("UPDATE trades SET call_id = ? WHERE id = ?", (c["id"], best["id"]))
            n += 1
    return {"taken": n, "untaken": conn.execute("SELECT COUNT(*) FROM calls WHERE taken = 0").fetchone()[0]}
