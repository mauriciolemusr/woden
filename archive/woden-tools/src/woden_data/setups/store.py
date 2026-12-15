"""Lane L8 state: one SQLite file (`setups.sqlite`, next to the bars store) and the hot-list JSON file.

Tables: kv (core universe, sector map, 2-year lines), flags (one row per flag per run, for later grading),
hot (names on the hot list and why). The file is its own: no other lane writes here.
"""

import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, updated TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS flags (
    run_date TEXT NOT NULL, symbol TEXT NOT NULL, setup TEXT NOT NULL, side TEXT NOT NULL,
    score REAL, rank INTEGER, body TEXT NOT NULL, PRIMARY KEY (run_date, symbol, setup)
);
CREATE TABLE IF NOT EXISTS hot (
    symbol TEXT PRIMARY KEY, first_date TEXT NOT NULL, last_flag_date TEXT, reasons TEXT NOT NULL, body TEXT NOT NULL
);
"""


def db_file() -> Path:
    override = os.environ.get("WODEN_DATA_SETUPS_DB")
    return Path(override) if override else config.db_path().parent / "setups.sqlite"


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else db_file()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=config.DB_BUSY_TIMEOUT)
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ---- kv -------------------------------------------------------------

    def kv_get(self, key: str):
        row = self.conn.execute("SELECT updated, body FROM kv WHERE key = ?", (key,)).fetchone()
        return None if row is None else (datetime.fromisoformat(row[0]), json.loads(row[1]))

    def kv_put(self, key: str, body, when: datetime) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO kv (key, updated, body) VALUES (?, ?, ?)", (key, when.isoformat(timespec="seconds"), json.dumps(body))
            )

    # ---- flags ----------------------------------------------------------

    def save_flags(self, run_date: str, flags: list[dict]) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM flags WHERE run_date = ?", (run_date,))
            self.conn.executemany(
                "INSERT OR REPLACE INTO flags (run_date, symbol, setup, side, score, rank, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(run_date, f["symbol"], f["setup"], f["side"], f.get("score"), f.get("rank"), json.dumps(f)) for f in flags],
            )

    def flag_count(self, run_date: str) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM flags WHERE run_date = ?", (run_date,)).fetchone()[0]

    # ---- hot ------------------------------------------------------------

    def load_hot(self) -> dict[str, dict]:
        out = {}
        for sym, first, last, reasons, body in self.conn.execute("SELECT symbol, first_date, last_flag_date, reasons, body FROM hot"):
            out[sym] = {"firstDate": first, "lastFlagDate": last, "reasons": json.loads(reasons), **json.loads(body)}
        return out

    def save_hot(self, hot: dict[str, dict]) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM hot")
            for sym, h in hot.items():
                extra = {k: v for k, v in h.items() if k not in ("firstDate", "lastFlagDate", "reasons")}
                self.conn.execute(
                    "INSERT INTO hot (symbol, first_date, last_flag_date, reasons, body) VALUES (?, ?, ?, ?, ?)",
                    (sym, h["firstDate"], h.get("lastFlagDate"), json.dumps(h["reasons"]), json.dumps(extra)),
                )


def weekdays_between(a: str, b: str) -> int:
    """Weekdays after date `a` up to and including date `b` (holidays are not modelled). 0 when b <= a."""
    d, end, n = date.fromisoformat(a), date.fromisoformat(b), 0
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


HOT_MAX = 20
HOT_KEEP_SESSIONS = 5
HOT_REPORT_SLOTS = 6


def update_hot(prev: dict[str, dict], run_date: str, flags: list[dict], reporting_soon: list[dict]) -> dict[str, dict]:
    """New hot list (design 2.2): top wider-market flags by rank, names that report within 2 sessions, and carried-over
    names that had a flag in the last 5 sessions. At most HOT_MAX names. `flags` is ranked, best first.
    `reporting_soon`: [{"symbol", "date", "time", "sessions"}] (already liquid names of the universe)."""
    chosen: dict[str, dict] = {}

    def add(sym, reason, **extra):
        h = chosen.setdefault(
            sym, {"firstDate": prev.get(sym, {}).get("firstDate", run_date), "lastFlagDate": prev.get(sym, {}).get("lastFlagDate"), "reasons": []}
        )
        if reason not in h["reasons"]:
            h["reasons"].append(reason)
        h.update(extra)

    for r in reporting_soon[:HOT_REPORT_SLOTS]:
        add(r["symbol"], "reports in 2 sessions", reportDate=r["date"], reportTime=r["time"])
    seen_flag = set()
    for f in flags:
        if len(chosen) >= HOT_MAX:
            break
        if f["symbol"] in seen_flag:
            continue
        seen_flag.add(f["symbol"])
        add(f["symbol"], "flag " + f["setup"], lastFlagDate=run_date, side=f["side"], setup=f["setup"], score=f.get("score"))
    for sym, h in prev.items():  # carry over: a flag in the last 5 sessions
        if len(chosen) >= HOT_MAX:
            break
        last = h.get("lastFlagDate")
        if sym not in chosen and last and weekdays_between(last, run_date) <= HOT_KEEP_SESSIONS:
            carried = {k: v for k, v in h.items() if k not in ("firstDate", "lastFlagDate", "reasons")}
            add(sym, "carried: flag within 5 sessions", lastFlagDate=last, **carried)
    for sym, h in chosen.items():
        last = h.get("lastFlagDate")
        h["sessionsLeft"] = None if not last else max(0, HOT_KEEP_SESSIONS - weekdays_between(last, run_date))
    return chosen
