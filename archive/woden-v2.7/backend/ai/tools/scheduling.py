"""
Woden v2 — schedule_heartbeat Tool

Allows Woden to propose a custom heartbeat cycle at a specific time or interval.
Non-blocking: Woden proposes and moves on immediately; the user approves separately
via UI or Telegram yes/no reply.

Guards:
  - run_at must be in the future (up to 7 days)
  - interval_minutes ≥ 10, ≤ 1440
  - max_runs ≤ 12
  - Total pending+active custom jobs ≤ 10
  - Duplicate detection: reject if identical (schedule_type + run_at) pending/approved/active
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

logger = logging.getLogger("woden.tools.scheduling")

CT = ZoneInfo("America/Chicago")


def _user_tz() -> ZoneInfo:
    """Return the user's configured timezone. Falls back to America/Chicago."""
    try:
        from backend.config import config
        tz_name = config.get("user.timezone", "America/Chicago")
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("America/Chicago")

NEXT_ACTIONS_FILE = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory" / "next_actions.md"

VALID_SCHEDULE_TYPES = {
    "morning_scan", "watchlist_scan", "eod_review", "weekend_research", "position_check"
}

MAX_JOBS = 10
MAX_DAYS_AHEAD = 7
MIN_INTERVAL_MINUTES = 10
MAX_INTERVAL_MINUTES = 1440
MAX_MAX_RUNS = 12
DEFAULT_MAX_RUNS = 6

# ---------------------------------------------------------------------------
# Tool Schema
# ---------------------------------------------------------------------------

SCHEDULE_HEARTBEAT_SCHEMA: dict = {
    "name": "schedule_heartbeat",
    "description": (
        "Manage custom heartbeat cycles. Actions: 'create' (default) to propose a new cycle, "
        "'cancel' to cancel a pending/active job by job_id, 'list' to show all pending/active jobs. "
        "Non-blocking — Woden does not wait for user approval. Returns immediately."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create", "cancel", "list"],
                "description": "Action to perform. Default 'create'.",
            },
            "job_id": {
                "type": "string",
                "description": "Job ID to cancel (required for action='cancel').",
            },
            "schedule_type": {
                "type": "string",
                "enum": list(VALID_SCHEDULE_TYPES),
                "description": "Which heartbeat cycle to run.",
            },
            "trigger": {
                "type": "string",
                "enum": ["once", "interval"],
                "description": (
                    "'once' = run at a specific datetime. "
                    "'interval' = run every N minutes for up to max_runs times."
                ),
            },
            "run_at": {
                "type": "string",
                "description": (
                    "Required for trigger=once. "
                    "Datetime in the user's local timezone — Central Time (America/Chicago) — "
                    "ISO-8601 format, e.g. '2026-02-23T14:30:00'. All times are CT. "
                    "CRITICAL: Do NOT round to the nearest 5 or 10 minutes. Use the EXACT "
                    "time shown in context and add the requested minutes precisely. "
                    "Example: context shows '4:41 PM CST', user says 'in 2 minutes' → "
                    "run_at = '2026-02-21T16:43:00' (not 16:45 or 16:50). "
                    "Must be in the future, within 7 days."
                ),
            },
            "interval_minutes": {
                "type": "integer",
                "description": (
                    "Required for trigger=interval. "
                    f"Minutes between runs. Min {MIN_INTERVAL_MINUTES}, max {MAX_INTERVAL_MINUTES}."
                ),
                "minimum": MIN_INTERVAL_MINUTES,
                "maximum": MAX_INTERVAL_MINUTES,
            },
            "max_runs": {
                "type": "integer",
                "description": (
                    "For trigger=interval: maximum number of runs before auto-removal. "
                    f"Default {DEFAULT_MAX_RUNS}, max {MAX_MAX_RUNS}."
                ),
                "minimum": 1,
                "maximum": MAX_MAX_RUNS,
            },
            "reason": {
                "type": "string",
                "description": (
                    "Why you're scheduling this. Shown in the approval card and Telegram message. "
                    "Be specific: 'NVDA Q4 earnings Tuesday after close. Need pre-market context.'"
                ),
            },
            "label": {
                "type": "string",
                "description": (
                    "Short label, e.g. 'NVDA pre-earnings'. "
                    "Shown in the feed and Telegram. Optional but recommended."
                ),
            },
            "task": {
                "type": "string",
                "description": (
                    "Optional: the specific task for Claude to perform when this heartbeat fires. "
                    "If provided, replaces the default schedule_type analysis cycle. "
                    "Examples: 'Send me a Telegram message confirming the pipeline works', "
                    "'Check NVDA price and alert if it crossed $150', "
                    "'Look up any overnight news on my positions and summarize in Telegram'. "
                    "If omitted, runs the standard {schedule_type} analysis."
                ),
            },
        },
        "required": ["schedule_type", "trigger", "reason"],
    },
}

SCHEDULING_TOOL_SCHEMAS: list[dict] = [SCHEDULE_HEARTBEAT_SCHEMA]


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

async def execute_schedule_heartbeat(input: dict) -> dict:
    """
    Validate inputs, create a CustomJob, broadcast WebSocket event,
    append to next_actions.md, and optionally forward to Telegram.
    Returns immediately — non-blocking.
    Supports action='cancel' and action='list' (Phase 8c).
    """
    from backend.heartbeat.custom_jobs import CustomJob, get_custom_job_store

    action = input.get("action", "create")

    # Phase 8c: Cancel action
    if action == "cancel":
        job_id = input.get("job_id", "")
        if not job_id:
            return {"error": "job_id is required for cancel action"}
        store = get_custom_job_store()
        cancelled = store.cancel(job_id)
        if cancelled:
            try:
                from backend.heartbeat.scheduler import get_heartbeat_scheduler
                scheduler = get_heartbeat_scheduler()
                if scheduler:
                    scheduler.remove_custom_job(job_id)
            except Exception:
                pass
            return {"status": "cancelled", "job_id": job_id}
        return {"error": f"Job {job_id[:8]} not found or already cancelled"}

    # Phase 8c: List action
    if action == "list":
        store = get_custom_job_store()
        jobs = []
        for job in store.list_active() + store.list_pending():
            jobs.append({
                "job_id": job.id,
                "schedule_type": job.schedule_type,
                "trigger": job.trigger,
                "run_at": job.run_at,
                "interval_minutes": job.interval_minutes,
                "label": job.label,
                "status": job.status.value if hasattr(job.status, "value") else job.status,
                "runs_completed": job.runs_completed,
            })
        return {"jobs": jobs, "count": len(jobs)}

    schedule_type = input.get("schedule_type", "")
    trigger = input.get("trigger", "")
    run_at_raw = input.get("run_at")
    interval_minutes = input.get("interval_minutes")
    max_runs = input.get("max_runs", DEFAULT_MAX_RUNS)
    reason = (input.get("reason") or "").strip()
    label = (input.get("label") or "").strip()
    task = (input.get("task") or "").strip() or None

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    if schedule_type not in VALID_SCHEDULE_TYPES:
        return {"error": f"Invalid schedule_type '{schedule_type}'. Must be one of: {sorted(VALID_SCHEDULE_TYPES)}"}

    if trigger not in ("once", "interval"):
        return {"error": "trigger must be 'once' or 'interval'"}

    if not reason:
        return {"error": "reason is required"}

    user_tz = _user_tz()
    now_local = datetime.now(user_tz)
    run_at_iso: str | None = None

    if trigger == "once":
        if not run_at_raw:
            return {"error": "run_at is required for trigger=once"}
        try:
            run_at_dt = datetime.fromisoformat(run_at_raw)
            # Treat naive datetimes as user's local time
            if run_at_dt.tzinfo is None:
                run_at_dt = run_at_dt.replace(tzinfo=user_tz)
        except ValueError:
            return {"error": f"run_at '{run_at_raw}' is not a valid ISO-8601 datetime"}

        if run_at_dt <= now_local:
            local_str = now_local.strftime("%-I:%M %p %Z")
            return {
                "error": (
                    f"run_at must be in the future. "
                    f"Current local time is {local_str}. "
                    f"Got: {run_at_raw!r}"
                )
            }

        max_future = now_local + timedelta(days=MAX_DAYS_AHEAD)
        if run_at_dt > max_future:
            return {"error": f"run_at must be within {MAX_DAYS_AHEAD} days (got {run_at_raw!r})"}

        # Store as ET-localized ISO for APScheduler consistency
        run_at_iso = run_at_dt.astimezone(CT).isoformat()

    elif trigger == "interval":
        if interval_minutes is None:
            return {"error": "interval_minutes is required for trigger=interval"}
        if not isinstance(interval_minutes, int) or interval_minutes < MIN_INTERVAL_MINUTES:
            return {"error": f"interval_minutes must be ≥ {MIN_INTERVAL_MINUTES}"}
        if interval_minutes > MAX_INTERVAL_MINUTES:
            return {"error": f"interval_minutes must be ≤ {MAX_INTERVAL_MINUTES}"}
        if max_runs is not None and max_runs > MAX_MAX_RUNS:
            return {"error": f"max_runs must be ≤ {MAX_MAX_RUNS}"}

    # ------------------------------------------------------------------
    # Guards
    # ------------------------------------------------------------------

    store = get_custom_job_store()

    if store.count_active_or_pending() >= MAX_JOBS:
        return {
            "error": (
                f"Too many pending/active custom jobs ({MAX_JOBS} max). "
                "Approve or cancel existing ones first."
            )
        }

    if trigger == "once" and store.has_duplicate(schedule_type, run_at_iso):
        return {
            "error": (
                f"A custom {schedule_type} job at {run_at_iso} is already pending or active. "
                "No duplicate submitted."
            )
        }

    # ------------------------------------------------------------------
    # Create job
    # ------------------------------------------------------------------

    job = CustomJob.new(
        schedule_type=schedule_type,
        trigger=trigger,
        run_at=run_at_iso,
        interval_minutes=interval_minutes if trigger == "interval" else None,
        max_runs=max_runs if trigger == "interval" else None,
        reason=reason,
        label=label,
        task=task,
    )
    store.add(job)

    # ------------------------------------------------------------------
    # Broadcast WebSocket schedule_proposal
    # ------------------------------------------------------------------

    try:
        from backend.main import app_state
        if app_state.websocket_manager:
            payload = {
                "job_id": job.id,
                "schedule_type": job.schedule_type,
                "trigger": job.trigger,
                "run_at": job.run_at,
                "interval_minutes": job.interval_minutes,
                "max_runs": job.max_runs,
                "label": job.label,
                "reason": job.reason,
                "created_at": job.created_at,
                "timeout_minutes": 60,
            }
            await app_state.websocket_manager.broadcast_event("schedule_proposal", payload)
    except Exception as e:
        logger.debug(f"WebSocket broadcast failed (non-critical): {e}")

    # ------------------------------------------------------------------
    # Append to next_actions.md
    # ------------------------------------------------------------------

    try:
        _append_next_actions(job)
    except Exception as e:
        logger.debug(f"next_actions.md append failed (non-critical): {e}")

    # ------------------------------------------------------------------
    # Forward to Telegram
    # ------------------------------------------------------------------

    try:
        from backend.main import app_state
        if app_state.alert_service:
            await app_state.alert_service.alert_schedule_proposal(
                job_id=job.id,
                schedule_type=job.schedule_type,
                trigger=job.trigger,
                run_at=job.run_at,
                interval_minutes=job.interval_minutes,
                max_runs=job.max_runs,
                reason=job.reason,
                label=job.label,
            )
    except Exception as e:
        logger.debug(f"Telegram forward failed (non-critical): {e}")

    # ------------------------------------------------------------------
    # Return immediately
    # ------------------------------------------------------------------

    label_display = f" ({label})" if label else ""
    if trigger == "once":
        tz_abbr = datetime.now(_user_tz()).strftime("%Z")
        schedule_desc = f"once at {run_at_iso} {tz_abbr}"
    else:
        runs_note = f" up to {max_runs} times" if max_runs else ""
        schedule_desc = f"every {interval_minutes}min{runs_note}"

    return {
        "status": "pending_approval",
        "job_id": job.id,
        "label": label or schedule_type,
        "message": (
            f"Proposal sent{label_display}: {schedule_type} {schedule_desc}. "
            "Awaiting your approval via UI or Telegram."
        ),
    }


def _append_next_actions(job: "CustomJob") -> None:
    """Append a PENDING APPROVAL entry to next_actions.md for cross-cycle awareness."""
    from datetime import date

    if trigger := job.trigger:
        if trigger == "once":
            tz_abbr = datetime.now(_user_tz()).strftime("%Z")
            sched = f"at {job.run_at} {tz_abbr}"
        else:
            runs_note = f" x{job.max_runs}" if job.max_runs else ""
            sched = f"every {job.interval_minutes}min{runs_note}"

    label_part = f" → {job.label}" if job.label else ""
    today = date.today().isoformat()
    entry = (
        f"- [PENDING APPROVAL] Custom {job.schedule_type}{label_part} "
        f"{sched} ({job.id[:8]}) ({today})\n"
    )

    NEXT_ACTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(NEXT_ACTIONS_FILE, "a") as f:
        f.write(entry)


SCHEDULING_TOOL_EXECUTORS: dict = {
    "schedule_heartbeat": execute_schedule_heartbeat,
}
