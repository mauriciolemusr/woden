"""SQLite store of the watch sweep: `var/watch.sqlite`. Tables: sweeps, watch_ticks, triggers, pending, base, board_checks.

One row per symbol per sweep in `watch_ticks`. A missing value is NULL here and the word MISSING in the output.
"""

import json
import sqlite3
from pathlib import Path

from .. import config as _config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sweeps (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, slot TEXT NOT NULL, session TEXT NOT NULL,
  started_utc TEXT, seconds REAL, asked INTEGER, stored INTEGER, missing INTEGER, stale INTEGER,
  status TEXT, warnings TEXT, UNIQUE(day, slot)
);
CREATE TABLE IF NOT EXISTS watch_ticks (
  id INTEGER PRIMARY KEY, sweep_id INTEGER, day TEXT NOT NULL, slot TEXT NOT NULL, ts_utc TEXT, ts_ct TEXT,
  session TEXT, symbol TEXT NOT NULL, status TEXT NOT NULL,
  last REAL, bid REAL, ask REAL, open REAL, day_high REAL, day_low REAL, prev_close REAL, volume INTEGER,
  trade_ts INTEGER, quote_status TEXT, price_kind TEXT, source TEXT, as_of TEXT,
  day_move REAL, move_open REAL, move_15 REAL, move_30 REAL, range_pos REAL, pace REAL,
  vs_sector REAL, vs_market REAL, spread REAL,
  UNIQUE(day, slot, symbol)
);
CREATE INDEX IF NOT EXISTS watch_ticks_symbol_day ON watch_ticks(symbol, day, slot);
CREATE TABLE IF NOT EXISTS triggers (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, slot TEXT, ts_ct TEXT, symbol TEXT NOT NULL, type TEXT NOT NULL,
  level_key TEXT NOT NULL, direction TEXT, strong INTEGER, price REAL, summary TEXT, data TEXT,
  action TEXT, wake_path TEXT, close_held INTEGER, grade_close REAL, grade_1s REAL, grade_5s REAL,
  UNIQUE(day, symbol, type, level_key)
);
CREATE TABLE IF NOT EXISTS pending (
  day TEXT, symbol TEXT, type TEXT, level_key TEXT, slot TEXT, PRIMARY KEY(day, symbol, type, level_key)
);
CREATE TABLE IF NOT EXISTS base (symbol TEXT PRIMARY KEY, built_day TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS board_checks (id INTEGER PRIMARY KEY, day TEXT, slot TEXT, ts_ct TEXT, entries INTEGER, names TEXT);
"""

TICK_COLUMNS = (
    "sweep_id", "day", "slot", "ts_utc", "ts_ct", "session", "symbol", "status", "last", "bid", "ask", "open",
    "day_high", "day_low", "prev_close", "volume", "trade_ts", "quote_status", "price_kind", "source", "as_of",
    "day_move", "move_open", "move_15", "move_30", "range_pos", "pace", "vs_sector", "vs_market", "spread",
)


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else Path(_config.ROOT / "var" / "watch.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=_config.DB_BUSY_TIMEOUT)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def insert_sweep(conn, day, slot, session, started_utc, warnings) -> int:
    """Create (or reset) the sweep row. A second run of the same slot replaces the ticks of that slot."""
    old = conn.execute("SELECT id FROM sweeps WHERE day=? AND slot=?", (day, slot)).fetchone()
    if old:
        conn.execute("DELETE FROM watch_ticks WHERE sweep_id=?", (old["id"],))
        conn.execute("DELETE FROM sweeps WHERE id=?", (old["id"],))
    cur = conn.execute(
        "INSERT INTO sweeps(day, slot, session, started_utc, status, warnings) VALUES (?,?,?,?,?,?)",
        (day, slot, session, started_utc, "running", json.dumps(warnings)),
    )
    return cur.lastrowid


def finish_sweep(conn, sweep_id, seconds, asked, stored, missing, stale, status, warnings) -> None:
    conn.execute(
        "UPDATE sweeps SET seconds=?, asked=?, stored=?, missing=?, stale=?, status=?, warnings=? WHERE id=?",
        (round(seconds, 3), asked, stored, missing, stale, status, json.dumps(warnings), sweep_id),
    )


def insert_ticks(conn, rows: list[dict]) -> None:
    cols = ",".join(TICK_COLUMNS)
    marks = ",".join("?" for _ in TICK_COLUMNS)
    conn.executemany(
        f"INSERT OR REPLACE INTO watch_ticks({cols}) VALUES ({marks})",
        [tuple(r.get(c) for c in TICK_COLUMNS) for r in rows],
    )


def ticks_of_day(conn, day: str, before_slot: str | None = None) -> dict[str, list[dict]]:
    """{symbol: [tick, ...]} of one day by slot. `before_slot` keeps only earlier slots."""
    sql = "SELECT * FROM watch_ticks WHERE day=?"
    args: list = [day]
    if before_slot:
        sql += " AND slot < ?"
        args.append(before_slot)
    out: dict[str, list[dict]] = {}
    for row in sorted((dict(r) for r in conn.execute(sql, args)), key=lambda r: r["slot"]):
        out.setdefault(row["symbol"], []).append(row)
    return out


def tick(conn, day: str, slot: str, symbol: str) -> dict | None:
    row = conn.execute("SELECT * FROM watch_ticks WHERE day=? AND slot=? AND symbol=?", (day, slot, symbol)).fetchone()
    return dict(row) if row else None


def volume_samples(conn, symbol: str, before_day: str) -> dict[str, dict[str, int]]:
    """{day: {slot: day volume}} of the regular session, earlier days only (for the own pace curve)."""
    out: dict[str, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT day, slot, volume FROM watch_ticks WHERE symbol=? AND session='regular' AND volume IS NOT NULL AND day<?",
        (symbol, before_day),
    ):
        out.setdefault(r["day"], {})[r["slot"]] = r["volume"]
    return out


def save_base(conn, symbol: str, built_day: str, data: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO base(symbol, built_day, data) VALUES (?,?,?)", (symbol, built_day, json.dumps(data)))


def load_base(conn) -> dict[str, dict]:
    out = {}
    for r in conn.execute("SELECT symbol, built_day, data FROM base"):
        data = json.loads(r["data"])
        data["builtDay"] = r["built_day"]
        out[r["symbol"]] = data
    return out


def trigger_counts(conn, day: str) -> dict[str, int]:
    from .rules import TRIGGER_TYPES

    counts = {t: 0 for t in TRIGGER_TYPES}
    for r in conn.execute("SELECT type, COUNT(*) n FROM triggers WHERE day=? GROUP BY type", (day,)):
        counts[r["type"]] = r["n"]
    return counts


def triggers_of_day(conn, day: str, symbol: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM triggers WHERE day=?", [day]
    if symbol:
        sql += " AND symbol=?"
        args.append(symbol)
    return sorted((dict(r) for r in conn.execute(sql, args)), key=lambda r: r["id"])
