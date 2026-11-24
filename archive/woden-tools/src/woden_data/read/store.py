"""The daily read rows: `var/reads.sqlite` (own file; beside the main data DB, or env `WODEN_DATA_READS_DB`).

One row per read date. A new read on the same date replaces the row; the old version goes to `reads_history`.
The SPY result at 1, 5 and 10 sessions is filled later by `fill_results`, once those sessions are final.
"""

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from .. import config, market
from . import calc

ENV_DB = "WODEN_DATA_READS_DB"
HORIZONS = (1, 5, 10)

COLUMNS = (
    "read_date", "made_at", "revision", "direction_today", "direction", "why", "changes", "lean", "today_line",
    "mech_lean", "mech_score", "base_date", "base_close", "base_source", "inputs_json",
    *[f"r{n}_{part}" for n in HORIZONS for part in ("date", "close", "pct", "hit")],
    "scored_at",
)
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS reads (read_date TEXT PRIMARY KEY, made_at TEXT NOT NULL, revision INTEGER NOT NULL, "
    "direction_today TEXT NOT NULL, direction TEXT NOT NULL, why TEXT, changes TEXT, lean TEXT, today_line TEXT, "
    "mech_lean TEXT, mech_score INTEGER, base_date TEXT NOT NULL, base_close REAL NOT NULL, base_source TEXT, inputs_json TEXT, "
    + ", ".join(f"r{n}_date TEXT, r{n}_close REAL, r{n}_pct REAL, r{n}_hit INTEGER" for n in HORIZONS)
    + ", scored_at TEXT)",
    "CREATE TABLE IF NOT EXISTS reads_history (id INTEGER PRIMARY KEY AUTOINCREMENT, read_date TEXT NOT NULL, "
    "revision INTEGER NOT NULL, made_at TEXT NOT NULL, row_json TEXT NOT NULL)",
)


def path() -> Path:
    override = os.environ.get(ENV_DB)
    return Path(override) if override else config.db_path().parent / "reads.sqlite"


def connect(file: Path | str | None = None) -> sqlite3.Connection:
    target = Path(file) if file else path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=config.DB_BUSY_TIMEOUT)
    conn.row_factory = sqlite3.Row
    for statement in SCHEMA:
        conn.execute(statement)
    conn.commit()
    return conn


def _row(conn: sqlite3.Connection, day: str) -> dict | None:
    got = conn.execute("SELECT * FROM reads WHERE read_date = ?", (day,)).fetchone()
    return dict(got) if got else None


def save_read(
    conn: sqlite3.Connection, *, read_date: str, made_at: str, direction_today: str, direction: str, why: str | None,
    changes: str | None, lean: str | None, today_line: str | None, mech_lean: str | None, mech_score: int | None,
    base_date: str, base_close: float, base_source: str, inputs: dict | None,
) -> dict:
    """Insert or replace the read of `read_date`. The old row goes to history and the results restart empty."""
    old = _row(conn, read_date)
    revision = 1 if old is None else old["revision"] + 1
    with conn:
        if old is not None:
            conn.execute(
                "INSERT INTO reads_history (read_date, revision, made_at, row_json) VALUES (?, ?, ?, ?)",
                (read_date, old["revision"], old["made_at"], json.dumps(old)),
            )
        values = {
            "read_date": read_date, "made_at": made_at, "revision": revision, "direction_today": direction_today,
            "direction": direction, "why": why, "changes": changes, "lean": lean, "today_line": today_line,
            "mech_lean": mech_lean, "mech_score": mech_score, "base_date": base_date, "base_close": base_close,
            "base_source": base_source, "inputs_json": json.dumps(inputs) if inputs is not None else None,
        }
        names = list(values)
        conn.execute(
            f"INSERT OR REPLACE INTO reads ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            [values[n] for n in names],
        )
    return _row(conn, read_date)


def fill_results(conn: sqlite3.Connection, spy_rows: list[dict], now: datetime, scored_at: str) -> list[dict]:
    """Fill the SPY result at 1, 5 and 10 sessions for each row where that session is final. Return the filled cells.

    The sessions are counted on the SPY bars' own calendar (so holidays are right). A cell is filled once.
    A bar is final when its session has ended at `now`.
    """
    dates = [r["date"] for r in spy_rows]
    closes = {r["date"]: r["close"] for r in spy_rows}
    filled = []
    for row in sorted(conn.execute("SELECT * FROM reads").fetchall(), key=lambda r: r["read_date"]):
        for n in HORIZONS:
            if row[f"r{n}_pct"] is not None:
                continue
            idx = calc.session_index(dates, row["base_date"], n)
            if idx is None or not calc.bar_final(dates[idx], now, market.session_end):
                continue
            close = round(closes[dates[idx]], 4)
            pct = calc.pct_change(close, row["base_close"])
            if pct is None:
                continue
            called = row[calc.HORIZON_FIELD[n]]
            with conn:
                conn.execute(
                    f"UPDATE reads SET r{n}_date = ?, r{n}_close = ?, r{n}_pct = ?, r{n}_hit = ?, scored_at = ? WHERE read_date = ?",
                    (dates[idx], close, pct, int(calc.hit(called, pct, n)), scored_at, row["read_date"]),
                )
            filled.append({"read_date": row["read_date"], "sessions": n, "date": dates[idx], "pct": pct, "called": called, "hit": calc.hit(called, pct, n)})
    return filled


def rows(conn: sqlite3.Connection, limit: int | None = None) -> list[dict]:
    found = sorted((dict(r) for r in conn.execute("SELECT * FROM reads").fetchall()), key=lambda r: r["read_date"], reverse=True)
    return found[:limit] if limit else found


def score(conn: sqlite3.Connection) -> dict:
    """Hit counts per horizon and per called direction. `pending` = rows whose result is not final yet."""
    out = {}
    for n in HORIZONS:
        field = calc.HORIZON_FIELD[n]
        scored = conn.execute(f"SELECT {field} AS d, r{n}_hit AS h, r{n}_pct AS p FROM reads WHERE r{n}_hit IS NOT NULL").fetchall()
        pending = conn.execute(f"SELECT COUNT(*) FROM reads WHERE r{n}_hit IS NULL").fetchone()[0]
        by: dict = {}
        for r in scored:
            b = by.setdefault(r["d"], {"n": 0, "hits": 0})
            b["n"] += 1
            b["hits"] += r["h"]
        hits = sum(r["h"] for r in scored)
        out[f"{n}s"] = {
            "calledField": field, "band": calc.BANDS[n], "scored": len(scored), "hits": hits,
            "hitRate": round(hits / len(scored) * 100, 1) if scored else None, "pending": pending, "byDirection": by,
        }
    return out
