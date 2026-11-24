"""SQLite store for straddle snapshots. Append only.

The table holds numbers and the full snapshot JSON. A snapshot has no account
number and no token. The JSON still passes through `output.mask` before it is
written, as a second guard.
"""

import json
import os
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


# ---- option chain snapshots: one row per contract per day ----------------

CHAIN_SCHEMA = """
CREATE TABLE IF NOT EXISTS chain_snapshots (
    snap_date TEXT NOT NULL,
    osi_key TEXT NOT NULL,
    symbol TEXT NOT NULL,
    expiry TEXT NOT NULL,
    strike REAL,
    side TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    near_price REAL,
    quote_type TEXT,
    quote_time TEXT,
    bid REAL,
    ask REAL,
    last REAL,
    volume INTEGER,
    open_interest INTEGER,
    in_the_money TEXT,
    iv REAL,
    delta REAL,
    gamma REAL,
    theta REAL,
    vega REAL,
    PRIMARY KEY (snap_date, osi_key)
);
CREATE INDEX IF NOT EXISTS chain_snapshots_symbol ON chain_snapshots (symbol, expiry, snap_date);
"""

_CHAIN_COLUMNS = (
    "snap_date", "osi_key", "symbol", "expiry", "strike", "side", "taken_at", "near_price", "quote_type",
    "quote_time", "bid", "ask", "last", "volume", "open_interest", "in_the_money", "iv", "delta", "gamma",
    "theta", "vega",
)


def chain_db_path(path: str | Path | None = None) -> Path:
    if path:
        return Path(path)
    override = os.environ.get(config.CHAIN_SNAPSHOT_DB_ENV)
    return Path(override) if override else config.ROOT / config.CHAIN_SNAPSHOT_DB


def store_chain(rows: list[dict], path: str | Path | None = None) -> tuple[str, int]:
    """Write the contract rows. A second run on the same day replaces that day's row (the latest read wins).

    Return (file path, rows written). A row holds numbers and one OSI key: no account, no token.
    """
    target = chain_db_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    marks = ", ".join("?" for _ in _CHAIN_COLUMNS)
    with closing(sqlite3.connect(target)) as conn:
        conn.executescript(CHAIN_SCHEMA)
        with conn:
            conn.executemany(
                f"INSERT OR REPLACE INTO chain_snapshots ({', '.join(_CHAIN_COLUMNS)}) VALUES ({marks})",
                [tuple(row.get(name) for name in _CHAIN_COLUMNS) for row in rows],
            )
    return str(target), len(rows)
