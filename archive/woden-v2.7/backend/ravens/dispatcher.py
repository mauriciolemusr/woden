"""
Woden Raven Network — Dispatcher

Parallel dispatch of Raven agents with concurrency control.
Rate limit: max 3 concurrent Ravens at once (asyncio.Semaphore(3)).
Wave pattern: fast-signal group first, sector group second, slow-signal last.
"""

import asyncio
import logging
import time
from typing import Any

from backend.ravens.agent import run_raven
from backend.ravens.manager import get_active_ravens, load_report

logger = logging.getLogger(__name__)

# Max concurrent Raven calls — Phase 5d: Semaphore 3→5
_RAVEN_SEMAPHORE = asyncio.Semaphore(5)

# Phase 3f: Dispatch cooldown
_last_full_dispatch: float = 0.0
DISPATCH_COOLDOWN = 1800  # 30 min

# Dynamic wave builder replaces static wave lists (Phase 5d)
def _build_waves(active: set[str]) -> list[list[str]]:
    """Group active ravens into waves by interval from config metadata."""
    from backend.ravens.manager import get_raven_metadata
    metadata = get_raven_metadata()

    fast, medium, slow = [], [], []
    for name in active:
        interval = metadata.get(name, {}).get("interval_minutes", 60)
        if interval <= 30:
            fast.append(name)
        elif interval <= 60:
            medium.append(name)
        else:
            slow.append(name)

    waves = []
    if fast:
        waves.append(fast)
    if medium:
        waves.append(medium)
    if slow:
        waves.append(slow)
    return waves


# ---------------------------------------------------------------------------
# Single dispatch
# ---------------------------------------------------------------------------

async def dispatch_raven(
    name: str,
    task: str | None = None,
    urgent: bool = False,
) -> dict[str, Any]:
    """
    Dispatch a single Raven.

    Args:
        name: Raven name.
        task: Optional task override.
        urgent: If True, skip semaphore (used by Sentinel — time-critical).

    Returns:
        Raven report dict.
    """
    if urgent:
        return await run_raven(name, task_override=task)

    async with _RAVEN_SEMAPHORE:
        return await run_raven(name, task_override=task)


# ---------------------------------------------------------------------------
# Dispatch all Ravens (wave pattern)
# ---------------------------------------------------------------------------

async def dispatch_all_ravens(
    focus: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """
    Dispatch all active Ravens in wave order.

    Args:
        focus: Optional focus instruction injected into all tasks.
        force: Bypass cooldown (for morning_scan, sentinel urgent).

    Returns:
        Dict with all_reports (list), wave_summaries, total_flagged, elapsed_seconds.
    """
    global _last_full_dispatch

    # Phase 3f: Cooldown check
    if not force and (time.time() - _last_full_dispatch) < DISPATCH_COOLDOWN:
        from backend.ravens.aggregator import load_aggregated
        cached = load_aggregated(max_age_hours=2.0)
        if cached:
            logger.info("dispatch_all_ravens: within cooldown, returning cached aggregated")
            return {
                "all_reports": [],
                "ravens_dispatched": 0,
                "total_flagged": len(cached.get("all_flags", {})),
                "elapsed_seconds": 0,
                "focus": focus,
                "cached": True,
            }

    start = time.time()

    active = set(get_active_ravens())
    task = focus  # May be None — Ravens use their own mandates

    all_reports: list[dict[str, Any]] = []

    # Dynamic wave dispatch (Phase 5d)
    waves = _build_waves(active)
    for wave_names in waves:
        wave_reports = await _dispatch_wave(wave_names, task)
        all_reports.extend(wave_reports)

    elapsed = time.time() - start
    total_flagged = sum(len(r.get("flagged", [])) for r in all_reports)
    _last_full_dispatch = time.time()

    return {
        "all_reports": all_reports,
        "ravens_dispatched": len(all_reports),
        "total_flagged": total_flagged,
        "elapsed_seconds": round(elapsed, 1),
        "focus": focus,
    }


# ---------------------------------------------------------------------------
# Targeted dispatch (for Sentinel — time-boxed)
# ---------------------------------------------------------------------------

async def dispatch_targeted(
    names: list[str],
    task: str,
    timeout_s: int = 180,
) -> list[dict[str, Any]]:
    """
    Dispatch a specific set of Ravens with a timeout.

    Used by Sentinel — max 3min, gracefully degrades on timeout.

    Args:
        names: List of Raven names to dispatch.
        task: Task instruction for all Ravens.
        timeout_s: Max seconds to wait (default 180s / 3min).

    Returns:
        List of Raven report dicts (completed ones only if timeout hits).
    """
    try:
        results = await asyncio.wait_for(
            _dispatch_wave(names, task, urgent=True),
            timeout=timeout_s,
        )
        return results
    except asyncio.TimeoutError:
        logger.warning(
            f"Sentinel Ravens timed out after {timeout_s}s "
            f"(requested: {names}) — partial results returned"
        )
        # Return whatever reports were saved to disk
        partial = []
        for name in names:
            report = load_report(name)
            if report:
                partial.append(report)
        return partial


# ---------------------------------------------------------------------------
# Wave executor
# ---------------------------------------------------------------------------

async def _dispatch_wave(
    names: list[str],
    task: str | None,
    urgent: bool = False,
) -> list[dict[str, Any]]:
    """Run a group of Ravens concurrently."""
    if not names:
        return []

    tasks = [dispatch_raven(name, task=task, urgent=urgent) for name in names]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    reports: list[dict[str, Any]] = []
    for name, result in zip(names, results):
        if isinstance(result, Exception):
            logger.error(f"Raven {name} wave dispatch failed: {result}")
            reports.append({
                "raven": name,
                "error": True,
                "error_reason": str(result)[:200],
                "flagged": [],
                "screened_count": 0,
            })
        else:
            reports.append(result)

    return reports
