"""The ledger SQLite file: path, schema, one connection helper."""

import os
import sqlite3
from pathlib import Path

from .. import config

ENV_DB = "WODEN_LEDGER_DB"
DEFAULT_DB = config.ROOT / "var" / "ledger.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS fills(
    txn_id TEXT PRIMARY KEY, date TEXT NOT NULL, ts INTEGER NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
    ikey TEXT NOT NULL, action TEXT NOT NULL, qty REAL NOT NULL, price REAL, fee REAL, amount REAL NOT NULL,
    mult INTEGER NOT NULL, origin TEXT NOT NULL, descr TEXT, superseded INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS fills_ikey ON fills(ikey, ts);
CREATE TABLE IF NOT EXISTS flows(
    txn_id TEXT PRIMARY KEY, date TEXT NOT NULL, amount REAL NOT NULL, origin TEXT NOT NULL, descr TEXT);
CREATE TABLE IF NOT EXISTS trades(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ikey TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL,
    right TEXT, strike REAL, expiry TEXT, direction INTEGER NOT NULL, mult INTEGER NOT NULL,
    status TEXT NOT NULL, qty_open REAL NOT NULL, qty_bought REAL NOT NULL, avg_px REAL, cost REAL,
    proceeds REAL, pnl REAL, pnl_pct REAL, pnl_known INTEGER NOT NULL DEFAULT 1,
    entry_date TEXT, exit_date TEXT, exit_px REAL, origin TEXT NOT NULL, call_id INTEGER, note TEXT,
    mark_px REAL, mark_value REAL, mark_asof TEXT, mark_source TEXT,
    UNIQUE(ikey, entry_date, id));
CREATE TABLE IF NOT EXISTS trade_events(
    trade_id INTEGER NOT NULL, seq INTEGER NOT NULL, date TEXT NOT NULL, kind TEXT NOT NULL, qty REAL NOT NULL,
    price REAL, txn_id TEXT, PRIMARY KEY(trade_id, seq));
CREATE TABLE IF NOT EXISTS calls(
    id INTEGER PRIMARY KEY AUTOINCREMENT, made_at TEXT NOT NULL, made_date TEXT NOT NULL, symbol TEXT NOT NULL,
    side TEXT NOT NULL, vehicle TEXT NOT NULL, contract TEXT, horizon TEXT, conviction TEXT, setup TEXT, bucket TEXT,
    entry_lo REAL, entry_hi REAL, entry_px REAL, target REAL, target2 REAL, cut REAL, size_usd REAL,
    entry_plan TEXT NOT NULL DEFAULT 'one', thesis TEXT, thesis_breaks TEXT, expires_date TEXT,
    taken INTEGER NOT NULL DEFAULT 0, trade_id INTEGER, origin TEXT NOT NULL DEFAULT 'v2', source TEXT, ref TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS exits(
    id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id INTEGER NOT NULL, exit_date TEXT NOT NULL, kind TEXT NOT NULL,
    qty REAL NOT NULL, exit_px REAL, under_px REAL, under_entry REAL, under_source TEXT,
    reason TEXT NOT NULL DEFAULT 'unknown', woden_call TEXT, cut_level REAL, target_level REAL, delta REAL,
    logged_at TEXT NOT NULL, UNIQUE(trade_id, exit_date, kind, qty));
CREATE TABLE IF NOT EXISTS follows(
    exit_id INTEGER NOT NULL, n INTEGER NOT NULL, session_date TEXT NOT NULL, close REAL NOT NULL,
    source TEXT NOT NULL, asof TEXT NOT NULL, PRIMARY KEY(exit_id, n));
CREATE TABLE IF NOT EXISTS account_marks(
    date TEXT PRIMARY KEY, value REAL NOT NULL, source TEXT NOT NULL, asof TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lessons(
    id INTEGER PRIMARY KEY AUTOINCREMENT, week TEXT NOT NULL, text TEXT NOT NULL, plays TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def db_path() -> Path:
    override = os.environ.get(ENV_DB)
    return Path(override) if override else DEFAULT_DB


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(path) if path else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=config.DB_BUSY_TIMEOUT)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, value))


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None
