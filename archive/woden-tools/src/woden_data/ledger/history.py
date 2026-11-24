"""History load: the 7 past option trades, the PLAY/PRESENTED plays and the account marks of `woden.db`.

Read only on `woden.db`. Everything loaded is marked `pre-rebuild`. The 7 trades become synthetic fills. A synthetic fill
is marked `superseded` when the broker list has the same fill (same instrument, same side, within 2 days): the broker
fill is the better source (net of fees). Scout flags and WATCH/DROP plays are not calls and are not loaded.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from .fills import key_from_history_contract, OPTION_MULT

WODEN_DB = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/data/woden.db"
CALL_VERDICTS = ("PLAY", "PRESENTED")
SUPERSEDE_DAYS = 2


def _days(a: str, b: str) -> int:
    return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).days)


def read_history(path: str | Path = WODEN_DB) -> dict:
    """Return {'trades': [...], 'plays': [...], 'marks': [...]} as plain dicts. Raises FileNotFoundError."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError("woden.db not found")
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        trades = sorted((dict(r) for r in conn.execute("SELECT * FROM trades")), key=lambda r: r["id"])
        marks = sorted((dict(r) for r in conn.execute("SELECT date, value, source, as_of FROM account_marks")), key=lambda r: r["date"])
        marks = [m for m in marks if m["value"] is not None]
        marks_ok = True
        try:
            plays = sorted((dict(r) for r in conn.execute(
                f"SELECT * FROM plays WHERE verdict IN ({','.join('?' * len(CALL_VERDICTS))})", CALL_VERDICTS)), key=lambda r: (r["date"], r["id"]))
        except sqlite3.Error:
            plays, marks_ok = [], False
    finally:
        conn.close()
    return {"trades": trades, "plays": plays, "marks": marks, "marks_ok": marks_ok}


def load_history(conn: sqlite3.Connection, history: dict) -> dict:
    """Store the synthetic fills, calls and marks. Safe to run again (rows are keyed). Return counts."""
    n_trades = n_plays = n_marks = 0
    for t in history["trades"]:
        key = key_from_history_contract(t["contract"])
        if key is None or not t.get("entry_date") or t.get("entry_px") is None:
            continue
        ikey, symbol, kind = key
        qty = float(t.get("qty") or 1)
        cost = float(t["entry_px"]) * qty * OPTION_MULT
        rows = [(f"hist-open-{t['id']}", t["entry_date"], "buy", t["entry_px"], -cost)]
        if t.get("exit_date") and t.get("status") == "closed" and t.get("pnl") is not None:
            rows.append((f"hist-close-{t['id']}", t["exit_date"], "sell", t.get("exit_px"), cost + float(t["pnl"])))
        for txn_id, date, action, price, amount in rows:
            ts = int(datetime.fromisoformat(date).timestamp() * 1000)
            conn.execute(
                "INSERT OR IGNORE INTO fills(txn_id,date,ts,symbol,kind,ikey,action,qty,price,fee,amount,mult,origin,descr,superseded) "
                "VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,0)",
                (txn_id, date, ts, symbol, kind, ikey, action, qty, price, amount, OPTION_MULT, "pre-rebuild", f"woden.db trade {t['id']}"),
            )
        n_trades += 1
    for p in history["plays"]:
        side = str(p.get("side") or "").upper()
        if side not in ("CALL", "PUT") or not p.get("date") or not p.get("sym"):
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO calls(made_at,made_date,symbol,side,vehicle,contract,conviction,setup,entry_px,thesis,origin,source,ref) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (p.get("presented_at") or p["date"], p["date"], str(p["sym"]).upper(), side.lower(), "option", p.get("contract"),
             p.get("conviction"), p.get("setup") or p.get("play_type"), p.get("stock_px"), (p.get("reason") or "")[:300],
             "pre-rebuild", f"woden.db plays #{p['id']} ({p['verdict']})", f"hist-play-{p['id']}"),
        )
        n_plays += cur.rowcount
    for m in history["marks"]:
        cur = conn.execute("INSERT OR IGNORE INTO account_marks(date,value,source,asof) VALUES(?,?,?,?)",
                           (m["date"], m["value"], f"woden.db account_marks ({m.get('source')})", m.get("as_of") or m["date"]))
        n_marks += cur.rowcount
    mark_superseded(conn)
    return {"trades": n_trades, "plays": n_plays, "marks_new": n_marks}


def mark_superseded(conn: sqlite3.Connection) -> int:
    """Mark synthetic fills that have a broker twin. Idempotent: resets the marks, then sets them again."""
    conn.execute("UPDATE fills SET superseded = 0 WHERE origin = 'pre-rebuild'")
    hist = conn.execute("SELECT txn_id, date, ikey, action FROM fills WHERE origin = 'pre-rebuild'").fetchall()
    n = 0
    for h in hist:
        for b in conn.execute("SELECT date FROM fills WHERE origin = 'broker' AND ikey = ? AND action = ?", (h["ikey"], h["action"])):
            if _days(h["date"], b["date"]) <= SUPERSEDE_DAYS:
                conn.execute("UPDATE fills SET superseded = 1 WHERE txn_id = ?", (h["txn_id"],))
                n += 1
                break
    return n
