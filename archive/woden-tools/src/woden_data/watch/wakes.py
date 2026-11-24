"""Start one Woden analysis through the wake file (contract: `woden_data.wake.write_wake`, owner lane L3).

Until lane L3 is merged, a local writer follows the same contract (same folder, name, fields, atomic write, 6 h dedupe).
A wake file never trades and never messages Mauricio.
"""

import datetime as dt
import json
import os
import re
from pathlib import Path

from . import rules, schedule

SOURCE = "watch-sweep"
DEDUPE_HOURS = 6


def wake_dir() -> Path:
    return rules.state_dir() / "wake"


def _fallback_write(source, kind, symbol, summary, data, dedupe_key):
    folder = wake_dir()
    folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(schedule.CT)
    for old in folder.glob("*.json"):
        try:
            rec = json.loads(old.read_text(encoding="utf-8"))
            if rec.get("dedupe_key") == dedupe_key and (now - dt.datetime.fromisoformat(rec["ts"])).total_seconds() < DEDUPE_HOURS * 3600:
                return None
        except (OSError, ValueError, KeyError):
            continue
    safe_kind = re.sub(r"[^A-Za-z0-9:_-]", "", kind).replace(":", "-")
    path = folder / f"{now:%Y%m%dT%H%M%S}-{symbol or 'MARKET'}-{safe_kind}.json"
    rec = {"v": 1, "ts": now.isoformat(timespec="seconds"), "source": source, "kind": kind, "symbol": symbol,
           "summary": summary, "data": data, "dedupe_key": dedupe_key}
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def writer():
    """`woden_data.wake.write_wake` when lane L3 is merged, else the local writer."""
    try:
        from .. import wake  # type: ignore[attr-defined]

        return wake.write_wake
    except ImportError:
        return _fallback_write
