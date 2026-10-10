"""SQLite store: daily bars, a generic response cache and the cross-process rate table.

One file (`var/data.sqlite`, or the path in env `WODEN_DATA_DB`). The folder and the
schema are created on first use. Two processes can use the file at the same time:
every connection waits up to `config.DB_BUSY_TIMEOUT` for the lock, and the rate
table is changed inside a `BEGIN IMMEDIATE` transaction.

Times in the tables are UTC (ISO text, or epoch seconds in the rate table).
"""

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    symbol TEXT NOT NULL,
    date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, adj_close REAL, volume REAL,
    PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS bars_meta (
    symbol TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    meta TEXT NOT NULL,
    dropped INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS responses (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rate (
    host TEXT PRIMARY KEY,
    last_ts REAL NOT NULL
);
"""

BAR_FIELDS = ("open", "high", "low", "close", "adjClose", "volume")


@dataclass
class StoredBars:
    symbol: str
    source: str
    fetched_at: datetime  # UTC
    meta: dict
    dropped: int
    rows: list[dict]  # {"date", "open", "high", "low", "close", "adjClose", "volume"}


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(timezone.utc)


class Cache:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else config.db_path()
        self._conn: sqlite3.Connection | None = None

    # ---- connection ---------------------------------------------------

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.path), timeout=config.DB_BUSY_TIMEOUT, isolation_level=None
            )
            conn.executescript(SCHEMA)
            self._conn = conn
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def _txn(self):
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    # ---- daily bars ---------------------------------------------------

    def load_bars(self, symbol: str) -> StoredBars | None:
        head = self.conn.execute(
            "SELECT source, fetched_at, meta, dropped FROM bars_meta WHERE symbol = ?", (symbol,)
        ).fetchone()
        if head is None:
            return None
        rows = [
            {
                "date": r[0],
                "open": r[1],
                "high": r[2],
                "low": r[3],
                "close": r[4],
                "adjClose": r[5],
                "volume": r[6],
            }
            for r in self.conn.execute(
                "SELECT date, open, high, low, close, adj_close, volume FROM bars "
                "WHERE symbol = ?",
                (symbol,),
            )
        ]
        rows.sort(key=lambda r: r["date"])
        return StoredBars(symbol, head[0], _parse(head[1]), json.loads(head[2]), head[3], rows)

    def save_bars(
        self,
        symbol: str,
        source: str,
        rows: list[dict],
        meta: dict,
        dropped: int,
        fetched_at: datetime,
    ) -> None:
        with self._txn() as conn:
            conn.execute("DELETE FROM bars WHERE symbol = ?", (symbol,))
            conn.executemany(
                "INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (symbol, r["date"], r["open"], r["high"], r["low"], r["close"], r["adjClose"], r["volume"])
                    for r in rows
                ],
            )
            conn.execute(
                "INSERT OR REPLACE INTO bars_meta VALUES (?, ?, ?, ?, ?)",
                (symbol, source, _iso(fetched_at), json.dumps(meta), dropped),
            )

    # ---- generic response cache ----------------------------------------

    def get_response(self, key: str, ttl: float, now: datetime) -> tuple[str, datetime] | None:
        """Return (body, fetched_at) when the entry is younger than `ttl` seconds."""
        row = self.conn.execute(
            "SELECT body, fetched_at FROM responses WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        fetched = _parse(row[1])
        if now - fetched >= timedelta(seconds=ttl):
            return None
        return row[0], fetched

    def put_response(self, key: str, source: str, body: str, fetched_at: datetime) -> None:
        with self._txn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?)",
                (key, source, _iso(fetched_at), body),
            )

    # ---- rate table (shared by all processes) --------------------------

    def peek_wait(self, host: str, gap: float, now_ts: float) -> float:
        """Seconds until a request to `host` is allowed. 0 = now. Takes no slot."""
        row = self.conn.execute("SELECT last_ts FROM rate WHERE host = ?", (host,)).fetchone()
        if row is None:
            return 0.0
        return max(0.0, row[0] + gap - now_ts)

    def reserve_slot(self, host: str, gap: float, now_ts: float, max_wait: float) -> float | None:
        """Take the next request slot for `host`.

        Return the seconds to wait before the request (0 = go now). Return None, and
        take no slot, when the wait would reach `max_wait`.
        """
        with self._txn() as conn:
            row = conn.execute("SELECT last_ts FROM rate WHERE host = ?", (host,)).fetchone()
            slot = now_ts if row is None else max(now_ts, row[0] + gap)
            wait = slot - now_ts
            if wait >= max_wait:
                return None
            conn.execute("INSERT OR REPLACE INTO rate VALUES (?, ?)", (host, slot))
        return wait
