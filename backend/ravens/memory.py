"""
Woden Raven Network — Raven Memory

Per-raven history (rolling buffer of last 5 reports) and quality tracking.

C2: save_raven_history / load_raven_history
C3: update_raven_stats / load_raven_stats
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

RAVENS_DIR = Path(__file__).parent.parent.parent / "data" / "ravens"


# ---------------------------------------------------------------------------
# C2: Per-raven history — rolling buffer of last 5 reports
# ---------------------------------------------------------------------------

def save_raven_history(name: str, report: dict[str, Any]) -> None:
    """
    Append a 3-line summary to data/ravens/{name}/history.md.
    Keeps last 5 entries.
    """
    try:
        raven_dir = RAVENS_DIR / name
        raven_dir.mkdir(parents=True, exist_ok=True)
        history_path = raven_dir / "history.md"

        # Build summary line
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        flagged = report.get("flagged", [])
        flag_strs = []
        for f in flagged[:3]:
            flag_strs.append(f"{f.get('ticker', '?')} ({f.get('conviction', 0):.1f})")
        flags_text = ", ".join(flag_strs) if flag_strs else "none"
        macro = (report.get("macro_notes", "") or "")[:60]
        screened = report.get("screened_count", 0)
        entry = f"[{ts}] Flagged: {flags_text} | Macro: {macro} | {screened} screened"

        # Load existing entries
        existing: list[str] = []
        if history_path.exists():
            existing = [l for l in history_path.read_text(encoding="utf-8").splitlines() if l.strip()]

        # Keep last 5
        existing.append(entry)
        existing = existing[-5:]

        history_path.write_text("\n".join(existing) + "\n", encoding="utf-8")
    except Exception as e:
        logger.debug(f"save_raven_history({name}) failed: {e}")


def load_raven_history(name: str) -> str:
    """Load per-raven history for injection into system prompt."""
    try:
        history_path = RAVENS_DIR / name / "history.md"
        if not history_path.exists():
            return ""
        content = history_path.read_text(encoding="utf-8").strip()
        if not content:
            return ""
        return f"YOUR RECENT SCAN HISTORY:\n{content}\nReflect on prior flags — has the thesis evolved or expired?"
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# C3: Raven report quality tracking
# ---------------------------------------------------------------------------

def update_raven_stats(name: str, report: dict[str, Any]) -> None:
    """Update per-raven stats in data/ravens/{name}/stats.json."""
    try:
        raven_dir = RAVENS_DIR / name
        raven_dir.mkdir(parents=True, exist_ok=True)
        stats_path = raven_dir / "stats.json"

        stats: dict[str, Any] = {}
        if stats_path.exists():
            try:
                stats = json.loads(stats_path.read_text(encoding="utf-8"))
            except Exception:
                stats = {}

        stats["total_scans"] = stats.get("total_scans", 0) + 1
        flagged_count = len(report.get("flagged", []))
        total_flags = stats.get("total_flags", 0) + flagged_count
        stats["total_flags"] = total_flags
        stats["avg_flags"] = round(total_flags / stats["total_scans"], 2)
        stats["last_scan"] = datetime.now(timezone.utc).isoformat()

        stats_path.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug(f"update_raven_stats({name}) failed: {e}")


def load_raven_stats(name: str) -> dict[str, Any]:
    """Load per-raven stats."""
    try:
        stats_path = RAVENS_DIR / name / "stats.json"
        if stats_path.exists():
            return json.loads(stats_path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}
