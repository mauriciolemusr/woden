"""
Woden v2 — Custom Job Store

Persistent store for user-approved custom heartbeat cycles.
Jobs are proposed by Woden via schedule_heartbeat tool, approved by the user,
and executed by APScheduler.

Lifecycle:
  pending_approval → approved → active → completed
                              ↘ rejected
  active → cancelled (user-initiated)
"""

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

logger = logging.getLogger("woden.custom_jobs")

CUSTOM_JOBS_FILE = Path("data/custom_jobs.json")

JobStatus = Literal["pending_approval", "approved", "active", "completed", "rejected", "cancelled"]
TriggerType = Literal["once", "interval"]
ScheduleType = Literal[
    "morning_scan", "watchlist_scan", "eod_review", "weekend_research", "position_check"
]

VALID_SCHEDULE_TYPES = {
    "morning_scan", "watchlist_scan", "eod_review", "weekend_research", "position_check"
}


@dataclass
class CustomJob:
    id: str
    schedule_type: str
    trigger: TriggerType
    run_at: str | None                  # ISO-8601 string in ET, for trigger=once
    interval_minutes: int | None        # for trigger=interval
    max_runs: int | None                # interval only
    runs_completed: int
    reason: str
    label: str
    status: JobStatus
    created_at: float                   # unix timestamp
    approved_at: float | None
    task: str | None = None             # optional custom instruction for Claude when job fires

    @classmethod
    def new(
        cls,
        schedule_type: str,
        trigger: TriggerType,
        run_at: str | None,
        interval_minutes: int | None,
        max_runs: int | None,
        reason: str,
        label: str,
        task: str | None = None,
    ) -> "CustomJob":
        return cls(
            id=uuid.uuid4().hex,
            schedule_type=schedule_type,
            trigger=trigger,
            run_at=run_at,
            interval_minutes=interval_minutes,
            max_runs=max_runs,
            runs_completed=0,
            reason=reason,
            label=label,
            status="pending_approval",
            created_at=time.time(),
            approved_at=None,
            task=task,
        )

    def run_at_datetime(self) -> datetime | None:
        """Parse run_at string to datetime (ET-aware). Returns None if not set."""
        if not self.run_at:
            return None
        try:
            from datetime import timezone
            from zoneinfo import ZoneInfo
            CT = ZoneInfo("America/Chicago")
            dt = datetime.fromisoformat(self.run_at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=CT)
            return dt
        except Exception:
            return None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CustomJob":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


class CustomJobStore:
    """
    In-memory + JSON-persisted store for custom heartbeat jobs.

    Thread-safety: designed for single-process async use (asyncio).
    All mutations call save() immediately to persist.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, CustomJob] = {}

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def add(self, job: CustomJob) -> None:
        self._jobs[job.id] = job
        self.save()
        logger.info(f"Custom job added: {job.id[:8]} ({job.schedule_type} / {job.trigger})")

    def get(self, job_id: str) -> CustomJob | None:
        return self._jobs.get(job_id)

    def approve(self, job_id: str) -> CustomJob | None:
        job = self._jobs.get(job_id)
        if not job:
            logger.warning(f"approve: job {job_id[:8]} not found")
            return None
        if job.status != "pending_approval":
            logger.warning(f"approve: job {job_id[:8]} is not pending (status={job.status})")
            return None
        job.status = "approved"
        job.approved_at = time.time()
        self.save()
        logger.info(f"Custom job approved: {job_id[:8]}")
        return job

    def reject(self, job_id: str) -> CustomJob | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        job.status = "rejected"
        self.save()
        logger.info(f"Custom job rejected: {job_id[:8]}")
        return job

    def mark_active(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job:
            job.status = "active"
            self.save()

    def cancel(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job:
            job.status = "cancelled"
            self.save()
            logger.info(f"Custom job cancelled: {job_id[:8]}")

    def increment_runs(self, job_id: str) -> int:
        """Increment runs_completed. Marks job completed if max_runs reached. Returns new count."""
        job = self._jobs.get(job_id)
        if not job:
            return 0
        job.runs_completed += 1
        if job.max_runs and job.runs_completed >= job.max_runs:
            job.status = "completed"
            logger.info(f"Custom job completed (max_runs reached): {job_id[:8]}")
        self.save()
        return job.runs_completed

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def list_pending(self) -> list[CustomJob]:
        """Return jobs awaiting user approval, oldest first."""
        return sorted(
            [j for j in self._jobs.values() if j.status == "pending_approval"],
            key=lambda j: j.created_at,
        )

    def list_active(self) -> list[CustomJob]:
        """Return approved/active jobs (eligible for APScheduler registration)."""
        return [
            j for j in self._jobs.values()
            if j.status in ("approved", "active")
        ]

    def list_all(self) -> list[CustomJob]:
        """Return all jobs, newest first."""
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def count_active_or_pending(self) -> int:
        """Count jobs that are pending or active (for max-job guard)."""
        return sum(
            1 for j in self._jobs.values()
            if j.status in ("pending_approval", "approved", "active")
        )

    def has_duplicate(self, schedule_type: str, run_at: str | None) -> bool:
        """Detect duplicate: identical schedule_type + run_at already pending/approved/active."""
        if run_at is None:
            return False
        for job in self._jobs.values():
            if (
                job.schedule_type == schedule_type
                and job.run_at == run_at
                and job.status in ("pending_approval", "approved", "active")
            ):
                return True
        return False

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self) -> None:
        """Persist all jobs to JSON."""
        try:
            CUSTOM_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
            data = {job_id: job.to_dict() for job_id, job in self._jobs.items()}
            CUSTOM_JOBS_FILE.write_text(json.dumps(data, indent=2))
        except Exception as e:
            logger.error(f"Failed to save custom jobs: {e}")

    def load(self) -> None:
        """Restore jobs from JSON on startup."""
        if not CUSTOM_JOBS_FILE.exists():
            return
        try:
            raw = json.loads(CUSTOM_JOBS_FILE.read_text())
            self._jobs = {job_id: CustomJob.from_dict(d) for job_id, d in raw.items()}
            logger.info(f"Loaded {len(self._jobs)} custom jobs from disk")
        except Exception as e:
            logger.error(f"Failed to load custom jobs: {e}")


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

_store: CustomJobStore | None = None


def get_custom_job_store() -> CustomJobStore:
    """Get (or create) the global CustomJobStore singleton."""
    global _store
    if _store is None:
        _store = CustomJobStore()
        _store.load()
    return _store
