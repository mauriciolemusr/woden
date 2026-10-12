"""Local store of previews. A preview in status `unused` is the only way to place.

One SQLite file (`var/etrade-previews.sqlite`, or the path in WODEN_ETRADE_PREVIEW_DB).
The row holds the account key, because the place call needs it. The key is never
printed. Status life cycle:

    unused -> placing -> placed | placed_mismatch | failed | unknown
    unused -> expired      (the preview is older than PREVIEW_TTL_SECONDS)

`claim` moves `unused` to `placing` inside one write transaction. Two processes
cannot both claim the same preview. A row never goes back to `unused`.
"""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import clock, config
from .errors import UsageError

UNUSED = "unused"
PLACING = "placing"
PLACED = "placed"
PLACED_MISMATCH = "placed_mismatch"
FAILED = "failed"
EXPIRED = "expired"
UNKNOWN = "unknown"

STATE_UNKNOWN_REASON = "place state unknown: run `woden-etrade orders` before any new preview"

SCHEMA = """
CREATE TABLE IF NOT EXISTS previews (
    preview_id TEXT PRIMARY KEY,
    client_order_id TEXT NOT NULL,
    account_key TEXT NOT NULL,
    account_masked TEXT NOT NULL,
    request_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    order_id TEXT,
    updated_at TEXT NOT NULL,
    request_sha256 TEXT
);
"""


@dataclass
class Record:
    preview_id: str
    client_order_id: str
    account_key: str
    account_masked: str
    request: dict  # the exact request JSON, without PreviewIds
    created_at: datetime  # UTC
    status: str
    order_id: str | None = None
    request_sha256: str | None = None  # SHA-256 of the canonical request, set by `save`


def request_hash(request: dict) -> str:
    """SHA-256 of the request JSON with sorted keys. Same request, same hash."""
    canonical = json.dumps(request, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def db_path() -> Path:
    override = os.environ.get(config.PREVIEW_DB_ENV)
    return Path(override) if override else config.ROOT / config.PREVIEW_DB


def _now_text() -> str:
    return clock.now().astimezone(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)  # we run BEGIN ourselves
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(previews)")}
    if "request_sha256" not in columns:  # a file made before the hash existed
        conn.execute("ALTER TABLE previews ADD COLUMN request_sha256 TEXT")
    return conn


def _record(row) -> Record:
    return Record(
        preview_id=row[0],
        client_order_id=row[1],
        account_key=row[2],
        account_masked=row[3],
        request=json.loads(row[4]),
        created_at=datetime.fromisoformat(row[5]),
        status=row[6],
        order_id=row[7],
        request_sha256=row[8],
    )


_COLUMNS = (
    "preview_id, client_order_id, account_key, account_masked, request_json, "
    "created_at, status, order_id, request_sha256"
)


def save(
    preview_id: str,
    client_order_id: str,
    account_key: str,
    account_masked: str,
    request: dict,
    created_at: datetime,
) -> None:
    """Store a new preview as `unused`. `request` must not hold PreviewIds."""
    if "PreviewIds" in request:
        raise ValueError("the stored request must not hold PreviewIds")
    with closing(_connect()) as conn:
        conn.execute(
            "INSERT INTO previews (preview_id, client_order_id, account_key, account_masked, "
            "request_json, created_at, status, updated_at, request_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                preview_id,
                client_order_id,
                account_key,
                account_masked,
                json.dumps(request, ensure_ascii=True, separators=(",", ":")),
                created_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
                UNUSED,
                _now_text(),
                request_hash(request),
            ),
        )


def get(preview_id: str) -> Record | None:
    with closing(_connect()) as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM previews WHERE preview_id = ?", (preview_id,)
        ).fetchone()
    return _record(row) if row else None


def expires_at(record: Record) -> datetime:
    return record.created_at + timedelta(seconds=config.PREVIEW_TTL_SECONDS)


def _refusal(record: Record | None) -> UsageError | None:
    """The refusal for a record that cannot be placed now. None when it can."""
    if record is None:
        return UsageError("unknown preview id (preview first)")
    if record.status == UNUSED:
        if clock.now() - record.created_at > timedelta(seconds=config.PREVIEW_TTL_SECONDS):
            return UsageError("preview expired, re-preview")
        return None
    if record.status in (PLACING, UNKNOWN):
        return UsageError(STATE_UNKNOWN_REASON)
    if record.status == EXPIRED:
        return UsageError("preview expired, re-preview")
    return UsageError("preview already used")


def check(preview_id: str) -> Record:
    """Return the record when it can be placed now, else raise UsageError.

    Local only: no network call. A preview that is too old is marked `expired`.
    """
    record = get(preview_id)
    refusal = _refusal(record)
    if refusal:
        if record and record.status == UNUSED:
            set_status(preview_id, EXPIRED)
        raise refusal
    return record


def claim(preview_id: str) -> Record:
    """Check again and set `placing` in one write transaction. Raise UsageError if refused."""
    with closing(_connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM previews WHERE preview_id = ?", (preview_id,)
            ).fetchone()
            record = _record(row) if row else None
            refusal = _refusal(record)
            if refusal:
                if record and record.status == UNUSED:  # unused but too old
                    conn.execute(
                        "UPDATE previews SET status = ?, updated_at = ? "
                        "WHERE preview_id = ? AND status = ?",
                        (EXPIRED, _now_text(), preview_id, UNUSED),
                    )
                conn.execute("COMMIT")
                raise refusal
            changed = conn.execute(
                "UPDATE previews SET status = ?, updated_at = ? WHERE preview_id = ? AND status = ?",
                (PLACING, _now_text(), preview_id, UNUSED),
            ).rowcount
            conn.execute("COMMIT")
        except sqlite3.Error:
            conn.execute("ROLLBACK")
            raise
    if changed != 1:
        raise UsageError("preview already used")
    record.status = PLACING
    return record


def set_status(preview_id: str, status: str, order_id: str | None = None) -> None:
    with closing(_connect()) as conn:
        conn.execute(
            "UPDATE previews SET status = ?, order_id = COALESCE(?, order_id), updated_at = ? "
            "WHERE preview_id = ?",
            (status, order_id, _now_text(), preview_id),
        )
