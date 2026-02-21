"""
Woden v2 — Heartbeat Router

API endpoints for custom scheduled heartbeat job management:
  GET  /heartbeat/custom-jobs          — list pending and active jobs
  POST /heartbeat/custom-jobs/{id}/approve  — approve → add to APScheduler
  POST /heartbeat/custom-jobs/{id}/reject   — reject → remove from pending
  DELETE /heartbeat/custom-jobs/{id}        — cancel an active job
  POST /heartbeat/trigger/{schedule_type}   — manual ad-hoc trigger
"""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("woden.api.heartbeat")

router = APIRouter()


class RejectBody(BaseModel):
    reason: str = ""


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------

@router.get("/heartbeat/custom-jobs")
async def list_custom_jobs() -> dict:
    """List pending and active custom heartbeat jobs."""
    from backend.heartbeat.custom_jobs import get_custom_job_store

    store = get_custom_job_store()
    pending = store.list_pending()
    active = store.list_active()

    return {
        "pending": [j.to_dict() for j in pending],
        "active": [j.to_dict() for j in active],
        "counts": {
            "pending": len(pending),
            "active": len(active),
            "total_active_or_pending": store.count_active_or_pending(),
        },
    }


# ---------------------------------------------------------------------------
# Approve
# ---------------------------------------------------------------------------

@router.post("/heartbeat/custom-jobs/{job_id}/approve")
async def approve_custom_job(job_id: str) -> dict:
    """Approve a pending custom job → register with APScheduler."""
    from backend.heartbeat.custom_jobs import get_custom_job_store
    from backend.heartbeat.scheduler import get_heartbeat_scheduler

    store = get_custom_job_store()
    job = store.approve(job_id)
    if not job:
        raise HTTPException(
            status_code=404,
            detail=f"Job {job_id} not found or not in pending_approval status",
        )

    # Register with APScheduler
    scheduler = get_heartbeat_scheduler()
    if scheduler:
        scheduler.add_custom_job(job)
    else:
        logger.warning(f"Heartbeat scheduler not running; job {job_id[:8]} approved but not scheduled")

    # Broadcast
    _broadcast_resolved(job_id, "approved", source="ui")

    return {"job_id": job_id, "status": "approved"}


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------

@router.post("/heartbeat/custom-jobs/{job_id}/reject")
async def reject_custom_job(job_id: str, body: RejectBody = RejectBody()) -> dict:
    """Reject a pending custom job."""
    from backend.heartbeat.custom_jobs import get_custom_job_store

    store = get_custom_job_store()
    job = store.reject(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    _broadcast_resolved(job_id, "rejected", source="ui")

    return {"job_id": job_id, "status": "rejected"}


# ---------------------------------------------------------------------------
# Cancel (active → cancelled)
# ---------------------------------------------------------------------------

@router.delete("/heartbeat/custom-jobs/{job_id}")
async def cancel_custom_job(job_id: str) -> dict:
    """Cancel an approved/active custom job (removes from APScheduler)."""
    from backend.heartbeat.custom_jobs import get_custom_job_store
    from backend.heartbeat.scheduler import get_heartbeat_scheduler

    store = get_custom_job_store()
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    # Remove from APScheduler first
    scheduler = get_heartbeat_scheduler()
    if scheduler:
        scheduler.remove_custom_job(job_id)

    store.cancel(job_id)
    _broadcast_resolved(job_id, "cancelled", source="ui")

    return {"job_id": job_id, "status": "cancelled"}


# ---------------------------------------------------------------------------
# Manual trigger
# ---------------------------------------------------------------------------

@router.post("/heartbeat/trigger/{schedule_type}")
async def trigger_heartbeat(schedule_type: str) -> dict:
    """Manually trigger an ad-hoc heartbeat cycle."""
    from backend.heartbeat.scheduler import get_heartbeat_scheduler

    valid_types = {
        "morning_scan", "watchlist_scan", "eod_review",
        "weekend_research", "position_check", "memory_tidy",
    }
    if schedule_type not in valid_types:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown schedule_type '{schedule_type}'. Must be one of: {sorted(valid_types)}",
        )

    scheduler = get_heartbeat_scheduler()
    if not scheduler:
        raise HTTPException(status_code=503, detail="Heartbeat scheduler not running")

    success = await scheduler.trigger_manual(schedule_type)
    return {"success": success, "schedule_type": schedule_type}


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _broadcast_resolved(job_id: str, status: str, source: str) -> None:
    """Fire-and-forget WebSocket broadcast for schedule_resolved."""
    import asyncio
    try:
        from backend.main import app_state
        ws = app_state.websocket_manager
        if ws:
            asyncio.create_task(ws.broadcast_event("schedule_resolved", {
                "job_id": job_id,
                "status": status,
                "source": source,
            }))
    except Exception as e:
        logger.debug(f"schedule_resolved broadcast failed: {e}")
