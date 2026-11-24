"""Write one wake file per alert (contract: wake file, owner lane L3, `woden_data.wake.write_wake`).

A wake file starts one Woden analysis in its own session. It never places a trade and never messages him.
Until lane L3 is merged, this module writes the same file format itself (same folder, same fields, same 6-hour dedupe).
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
SIX_H = 6 * 3600


def wake_dir() -> Path:
    env = os.environ.get("WODEN_WAKE_DIR")
    if env:
        return Path(env)
    from .watchsets import workspace
    return workspace() / "state" / "wake"


def _kind(alert: dict) -> str:
    return "shock" if alert["event"].endswith("_shock") else "news"


def emit(alert: dict) -> Path | None:
    """Write the wake file for an alert (not for an update). Return the path, or None when deduped or an update."""
    if alert.get("kind") != "alert":
        return None
    lines = alert["text"].splitlines()
    summary = " ".join(x.replace("**", "").strip() for x in lines[:2])[:240]
    symbol = alert.get("symbol")
    try:
        from .. import wake  # lane L3
        return wake.write_wake("news-watch", _kind(alert), symbol, summary, alert.get("data") or {}, alert["dedupe_key"])
    except ImportError:
        pass
    folder = wake_dir()
    folder.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - SIX_H
    for f in folder.glob("*.json"):
        try:
            if f.stat().st_mtime >= cutoff and json.loads(f.read_text(encoding="utf-8")).get("dedupe_key") == alert["dedupe_key"]:
                return None
        except (OSError, ValueError):
            continue
    now = datetime.now(timezone.utc).astimezone(CT)
    body = {"v": 1, "ts": now.isoformat(timespec="seconds"), "source": "news-watch", "kind": _kind(alert), "symbol": symbol,
            "summary": summary, "data": alert.get("data") or {}, "dedupe_key": alert["dedupe_key"]}
    safe = re.sub(r"[^A-Za-z0-9]", "", symbol or "MARKET") or "MARKET"
    path = folder / f"{now.strftime('%Y%m%dT%H%M%S')}-{safe}-{_kind(alert)}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=True), encoding="utf-8")
    os.replace(tmp, path)
    return path
