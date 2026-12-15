"""Call store and the position plan (design 3.4, 4.1).

- Every call is stored when it is made, taken or not (owner decision 1: paper-track untaken calls). Own SQLite file
  `var/call.sqlite` (env WODEN_CALL_DB). Table `calls`: status `made` -> `placed`.
- On "placed", code writes the position plan: one JSON file per position, atomic (tmp + rename), in
  `workspace/state/position_plans/<SYMBOL>-<call_id>.json` (env WODEN_CALL_PLAN_DIR). Part 4 (tape-watch) reads it.
  It holds the thesis, target, cut level (a STOCK price, also for options), thesis-break facts and the events.
- Nothing here sends a trade. "placed" is a fact Woden reports after his own fill.
"""

import json
import os
import sqlite3
from pathlib import Path

from .. import config

PLAN_DIR = "C:/Users/you/AppData/Local/hermes/profiles/woden/workspace/state/position_plans"
PREMIUM_ALERT_PCT = -50.0  # owner decision 3: the premium loss is a second alert next to the stock-price cut level


def db_path() -> Path:
    return Path(os.environ.get("WODEN_CALL_DB") or config.ROOT / "var" / "call.sqlite")


def plan_dir() -> Path:
    return Path(os.environ.get("WODEN_CALL_PLAN_DIR") or PLAN_DIR)


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=config.DB_BUSY_TIMEOUT)
    db.execute(
        "CREATE TABLE IF NOT EXISTS calls (call_id TEXT PRIMARY KEY, made_at TEXT NOT NULL, symbol TEXT NOT NULL, "
        "direction TEXT NOT NULL, bucket TEXT NOT NULL, status TEXT NOT NULL, ready INTEGER NOT NULL, body TEXT NOT NULL, "
        "placed_at TEXT, plan_path TEXT)"
    )
    return db


def save_call(call: dict) -> None:
    with _connect() as db:
        db.execute(
            "INSERT OR REPLACE INTO calls (call_id, made_at, symbol, direction, bucket, status, ready, body) VALUES (?,?,?,?,?,'made',?,?)",
            (call["callId"], call["madeAt"], call["symbol"], call["direction"], call["bucket"], int(bool(call["ready"])), json.dumps(call)),
        )


def get_call(call_id: str) -> tuple[dict, str] | None:
    with _connect() as db:
        row = db.execute("SELECT body, status FROM calls WHERE call_id = ?", (call_id,)).fetchone()
    return (json.loads(row[0]), row[1]) if row else None


def count_calls() -> int:
    with _connect() as db:
        return db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]


def write_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def position_plan(call: dict, fill_price: float, qty: float, placed_at: str) -> dict:
    """The plan body from a call and the fill Woden reports. Pure."""
    veh = call.get("vehicle") or {}
    is_option = call["direction"] in ("call", "put")
    plan = {
        "v": 1, "callId": call["callId"], "symbol": call["symbol"], "name": call.get("name"), "direction": call["direction"],
        "bucket": call["bucket"], "status": "open", "placedAt": placed_at,
        "thesis": call.get("reason"), "confidence": call.get("confidence"), "horizonDays": call.get("horizonDays"),
        "horizonEnd": call.get("horizonEnd"),
        "fill": {"price": fill_price, "qty": qty, "unit": "contracts" if is_option else "shares"},
        "targets": [t["price"] for t in call.get("targets") or []],
        "cut": {"stockPrice": (call.get("cut") or {}).get("price"), "note": "a STOCK price level, also for options"},
        "killFacts": call.get("killFacts") or [],
        "events": call.get("events"),
        "premiumAlertPct": PREMIUM_ALERT_PCT if is_option else None,
        "option": {k: veh.get(k) for k in ("expiry", "strike", "right")} if is_option else None,
        "plannedEntry": call.get("entry"), "source": "call-build",
    }
    return plan


def mark_placed(call_id: str, fill_price: float, qty: float, placed_at: str) -> tuple[Path, dict]:
    """Write the position plan and flip the call to `placed`. Raises KeyError (no such call) or ValueError (already placed)."""
    found = get_call(call_id)
    if found is None:
        raise KeyError(call_id)
    call, status = found
    if status == "placed":
        raise ValueError(f"call {call_id} is already placed")
    plan = position_plan(call, fill_price, qty, placed_at)
    path = plan_dir() / f"{call['symbol']}-{call_id}.json"
    write_atomic(path, plan)
    with _connect() as db:
        db.execute("UPDATE calls SET status='placed', placed_at=?, plan_path=? WHERE call_id=?", (placed_at, str(path), call_id))
    return path, plan
