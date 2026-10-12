"""SQLite store for straddle snapshots. Append only.

The table holds numbers and the full snapshot JSON. A snapshot has no account
number and no token. The JSON still passes through `output.mask` before it is
written, as a second guard.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import config, output, tokens

SCHEMA = """
CREATE TABLE IF NOT EXISTS straddle_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    taken_at TEXT NOT NULL,
    symbol TEXT NOT NULL,
    earnings_date TEXT NOT NULL,
    earnings_time TEXT,
    expiry TEXT NOT NULL,
    strike REAL,
    underlying REAL,
    straddle_mid REAL,
    implied_move_pct REAL,
    iv_call REAL,
    iv_put REAL,
    json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS straddle_snapshots_symbol ON straddle_snapshots (symbol, earnings_date);
"""


def default_path() -> Path:
    return config.ROOT / config.SNAPSHOT_DB


def store(snapshots: list[dict], path: str | Path | None = None) -> tuple[str, int]:
    """Append the snapshots. Return (file path, rows written)."""
    target = Path(path) if path else default_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    taken_at = tokens.now_ny().isoformat(timespec="seconds")
    rows = []
    for data in snapshots:
        clean = output.mask(data)
        rows.append(
            (
                taken_at,
                clean["symbol"],
                clean["earnings"]["date"],
                clean["earnings"]["time"],
                clean["expiry"]["date"],
                clean["atm"]["strike"],
                clean["underlying"]["price"],
                clean["straddle"]["mid"],
                clean["straddle"]["impliedMovePct"],
                clean["call"]["iv"],
                clean["put"]["iv"],
                json.dumps(clean, ensure_ascii=True, separators=(",", ":")),
            )
        )
    with closing(sqlite3.connect(target)) as conn:
        conn.executescript(SCHEMA)
        with conn:
            conn.executemany(
                "INSERT INTO straddle_snapshots (taken_at, symbol, earnings_date, earnings_time, expiry, "
                "strike, underlying, straddle_mid, implied_move_pct, iv_call, iv_put, json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
    return str(target), len(rows)
