"""var/earnings.sqlite: one row per (symbol, report_date, phase) and the week lists.

Path: `--db`, else env WODEN_EARNINGS_DB, else `earnings.sqlite` next to the bar store (config.DEFAULT_DB).
A re-run replaces the row and keeps `first_written_at`. Lists and "not checked: <why>" notes live in `extra_json`.
"""

import json
import os
import sqlite3
from pathlib import Path

from .. import config

VERSION = 1
ENV_DB = "WODEN_EARNINGS_DB"

# number and text columns of earnings_snap, in table sequence (key columns and times come before them)
FIELDS: tuple[tuple[str, str], ...] = (
    ("report_time", "TEXT"), ("report_time_source", "TEXT"), ("snap_date", "TEXT"),
    ("close", "REAL"), ("close_date", "TEXT"), ("sma20", "REAL"), ("sma50", "REAL"), ("sma200", "REAL"),
    ("rsi14", "REAL"), ("atr14", "REAL"), ("atr_pct", "REAL"),
    ("volume_last", "REAL"), ("volume_avg20", "REAL"), ("volume_pace", "REAL"), ("rv20_pct", "REAL"),
    ("opt_expiry", "TEXT"), ("opt_price", "REAL"), ("straddle_mid", "REAL"), ("implied_move_pct", "REAL"),
    ("atm_iv_pct", "REAL"), ("iv_rv20", "REAL"),
    ("call_volume", "REAL"), ("put_volume", "REAL"), ("call_oi", "REAL"), ("put_oi", "REAL"),
    ("pc_vol_ratio", "REAL"), ("pc_oi_ratio", "REAL"),
    ("short_pct_float", "REAL"), ("days_to_cover", "REAL"), ("short_interest_shares", "REAL"),
    ("short_source", "TEXT"), ("short_asof", "TEXT"),
    ("news_count_3d", "INTEGER"), ("st_bullish", "INTEGER"), ("st_bearish", "INTEGER"), ("st_messages", "INTEGER"),
    ("ape_rank", "INTEGER"), ("ape_mentions", "INTEGER"),
    ("eps_consensus", "REAL"), ("eps_num_estimates", "INTEGER"), ("revenue_consensus", "REAL"), ("whisper_eps", "REAL"),
    ("eps_actual", "REAL"), ("eps_surprise_pct", "REAL"), ("revenue_actual", "REAL"), ("revenue_surprise_pct", "REAL"),
    ("guide", "TEXT"), ("guide_method", "TEXT"), ("filing_url", "TEXT"),
    ("before_close", "REAL"), ("before_close_date", "TEXT"), ("after_close", "REAL"), ("after_close_date", "TEXT"),
    ("move_1d_pct", "REAL"), ("move_5d_pct", "REAL"), ("move_5d_date", "TEXT"),
    ("actual_vs_implied", "REAL"), ("move_vs_atr", "REAL"),
    ("atm_iv_after_pct", "REAL"), ("iv_crush", "REAL"),
)
NAMES = tuple(n for n, _t in FIELDS)

_SNAP_DDL = (
    "CREATE TABLE IF NOT EXISTS earnings_snap (symbol TEXT NOT NULL, report_date TEXT NOT NULL, phase TEXT NOT NULL, "
    "mode TEXT NOT NULL, " + ", ".join(f"{n} {t}" for n, t in FIELDS)
    + ", extra_json TEXT, first_written_at TEXT NOT NULL, written_at TEXT NOT NULL, PRIMARY KEY (symbol, report_date, phase))"
)
_WEEK_DDL = (
    "CREATE TABLE IF NOT EXISTS earnings_week (week TEXT NOT NULL, symbol TEXT NOT NULL, rank INTEGER, session_rank INTEGER, "
    "company TEXT, report_date TEXT, report_time TEXT, source TEXT, fetched_at TEXT NOT NULL, PRIMARY KEY (week, symbol))"
)


def default_path() -> Path:
    env = os.environ.get(ENV_DB)
    return Path(env) if env else config.DEFAULT_DB.with_name("earnings.sqlite")


def connect_readonly(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    """For `--dry-run`: the real file opened read only; an empty in-memory store when the file is not there yet."""
    target = Path(path) if path else default_path()
    if not target.exists():
        return connect(":memory:")
    con = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True, timeout=config.DB_BUSY_TIMEOUT)
    con.row_factory = sqlite3.Row
    return con


def connect(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    if path == ":memory:":
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        return _init(con)
    target = Path(path) if path else default_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(target, timeout=config.DB_BUSY_TIMEOUT)
    con.row_factory = sqlite3.Row
    return _init(con)


def _init(con: sqlite3.Connection) -> sqlite3.Connection:
    con.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    if con.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 0:
        con.execute("INSERT INTO schema_version VALUES (?)", (VERSION,))
    con.execute(_SNAP_DDL)
    con.execute(_WEEK_DDL)
    con.commit()
    return con


def upsert_snap(con: sqlite3.Connection, symbol: str, report_date: str, phase: str, mode: str,
                values: dict, extra: dict, now_iso: str) -> None:
    """Write one row. A second write replaces every column and keeps `first_written_at`."""
    old = con.execute("SELECT first_written_at FROM earnings_snap WHERE symbol=? AND report_date=? AND phase=?",
                      (symbol, report_date, phase)).fetchone()
    first = old["first_written_at"] if old else now_iso
    cols = ["symbol", "report_date", "phase", "mode", *NAMES, "extra_json", "first_written_at", "written_at"]
    row = [symbol, report_date, phase, mode, *(values.get(n) for n in NAMES), json.dumps(extra, sort_keys=True), first, now_iso]
    con.execute(f"INSERT OR REPLACE INTO earnings_snap ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", row)
    con.commit()


def get_snap(con: sqlite3.Connection, symbol: str, report_date: str, phase: str) -> dict | None:
    row = con.execute("SELECT * FROM earnings_snap WHERE symbol=? AND report_date=? AND phase=?", (symbol, report_date, phase)).fetchone()
    return _plain(row)


def latest_snap(con: sqlite3.Connection, symbol: str, phase: str, on_or_before: str | None = None) -> dict | None:
    """The row of `phase` with the newest report date (not after `on_or_before` when given)."""
    sql = "SELECT * FROM earnings_snap WHERE symbol=? AND phase=?" + (" AND report_date<=?" if on_or_before else "")
    rows = con.execute(sql, (symbol, phase, *([on_or_before] if on_or_before else []))).fetchall()
    return _plain(max(rows, key=lambda r: r["report_date"]) if rows else None)


def _plain(row) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    out["extra"] = json.loads(out.pop("extra_json") or "{}")
    return out


def replace_week(con: sqlite3.Connection, week: str, rows: list[dict], fetched_at: str) -> None:
    """Write the week list: the rows of `week` are replaced as a whole."""
    con.execute("DELETE FROM earnings_week WHERE week=?", (week,))
    con.executemany(
        "INSERT INTO earnings_week (week, symbol, rank, session_rank, company, report_date, report_time, source, fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
        [(week, r["symbol"], r.get("rank"), r.get("sessionRank"), r.get("company"), r.get("date"), r.get("time"), r.get("source"), fetched_at) for r in rows],
    )
    con.commit()


def week_rows(con: sqlite3.Connection, week: str) -> list[dict]:
    rows = [dict(r) for r in con.execute("SELECT * FROM earnings_week WHERE week=?", (week,))]
    return sorted(rows, key=lambda r: (r["rank"] is None, r["rank"] or 0, r["report_date"] or "9", r["session_rank"] or 99))


def week_entry(con: sqlite3.Connection, symbol: str, since: str) -> dict | None:
    """The newest week-list row of `symbol` with a report date on or after `since`."""
    rows = con.execute("SELECT * FROM earnings_week WHERE symbol=? AND report_date>=?", (symbol, since)).fetchall()
    return dict(min(rows, key=lambda r: r["report_date"])) if rows else None
