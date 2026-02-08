"""
Woden v2 — Heartbeat Scheduler

APScheduler-based background process that runs alongside FastAPI.
Manages all scheduled wake-ups with market calendar awareness.

Weekday (market hours):
  - position_check: every HEARTBEAT_POSITION_CHECK_INTERVAL seconds (default 60)
  - watchlist_scan: every HEARTBEAT_WATCHLIST_SCAN_INTERVAL seconds (default 1800)
  - morning_scan: at HEARTBEAT_MORNING_SCAN time (default "09:30" ET)
  - eod_review: at HEARTBEAT_EOD_REVIEW time (default "16:15" ET)

Weekend:
  - weekend_research: every HEARTBEAT_WEEKEND_INTERVAL seconds (default 3h)
    Agent explores new opportunities, reviews past week, updates strategy.
    No trade proposals on weekends.

Features:
  - APScheduler with AsyncIOScheduler
  - Market calendar awareness (skips weekends/holidays for market jobs)
  - E*Trade auth token check before each cycle
  - Configurable via environment variables
  - Publishes results to the living feed via feed_publisher
  - Tracks health metrics for /api/health
"""

import logging
import os
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, SchedulerEvent

from backend.heartbeat.daily_tracker import DailyTracker
from backend.heartbeat.feed_publisher import (
    HEARTBEAT_SOURCES,
    publish_heartbeat_error,
    publish_heartbeat_message,
)
from backend.heartbeat.memory_loader import seed_memory_files
from backend.heartbeat.runner import HeartbeatRunner
from backend.market.calendar import get_market_calendar

logger = logging.getLogger("woden.heartbeat")

ET = ZoneInfo("America/New_York")


# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------

def _get_interval(env_var: str, default: int) -> int:
    return int(os.getenv(env_var, str(default)))


def _get_time(env_var: str, default: str) -> time:
    raw = os.getenv(env_var, default)
    parts = raw.split(":")
    return time(int(parts[0]), int(parts[1]))


class HeartbeatScheduler:
    """
    Manages all heartbeat schedules using APScheduler.

    Runs as a background process alongside the FastAPI app.
    Each job wrapper checks market calendar and auth before executing.
    """

    def __init__(self) -> None:
        self._scheduler = AsyncIOScheduler(timezone=ET)
        self._calendar = get_market_calendar()
        self._tracker = DailyTracker()
        self._runner = HeartbeatRunner(daily_tracker=self._tracker)
        self._started = False

        # Configurable intervals and times from env vars
        self._position_check_interval = _get_interval(
            "HEARTBEAT_POSITION_CHECK_INTERVAL", 60
        )
        self._watchlist_scan_interval = _get_interval(
            "HEARTBEAT_WATCHLIST_SCAN_INTERVAL", 1800
        )
        self._morning_scan_time = _get_time("HEARTBEAT_MORNING_SCAN", "09:30")
        self._eod_review_time = _get_time("HEARTBEAT_EOD_REVIEW", "16:15")
        self._weekend_interval = _get_interval(
            "HEARTBEAT_WEEKEND_INTERVAL", 10800  # 3 hours
        )

        # Health tracking
        self._last_heartbeat_run: datetime | None = None
        self._circuit_breaker_open = False

        # APScheduler event listeners
        self._scheduler.add_listener(self._on_job_executed, EVENT_JOB_EXECUTED)
        self._scheduler.add_listener(self._on_job_error, EVENT_JOB_ERROR)

    # ------------------------------------------------------------------
    # Auth guard
    # ------------------------------------------------------------------

    async def _check_auth(self) -> bool:
        """
        Check if E*Trade auth token is valid before a heartbeat cycle.

        Returns True if auth is valid or broker is not configured
        (heartbeat can still run for analysis-only mode).
        """
        try:
            from backend.main import app_state

            if app_state.broker_client is None:
                return True

            if app_state.token_store is not None:
                token_info = await app_state.token_store.get_token_info()
                if token_info and token_info.get("is_expired"):
                    logger.warning(
                        "E*Trade auth token expired — skipping heartbeat. "
                        "Re-authenticate via /api/auth/start"
                    )
                    return False

            return True
        except Exception as e:
            logger.debug(f"Auth check error (non-critical): {e}")
            return True

    # ------------------------------------------------------------------
    # Job wrappers (market-aware + auth-guarded)
    # ------------------------------------------------------------------

    async def _run_position_check(self) -> None:
        """Position check — only during regular market hours on trading days."""
        now = datetime.now(ET)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not self._calendar.is_market_open(now):
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("position_check")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("position_check", "heartbeat_position_check")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": result.tools_called, "usage": result.usage},
            )

    async def _run_watchlist_scan(self) -> None:
        """Watchlist scan — only during trading days (any session)."""
        now = datetime.now(ET)
        if not self._calendar.is_trading_day(now.date()):
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("watchlist_scan")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("research", "heartbeat_research")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": result.tools_called, "usage": result.usage},
            )

    async def _run_morning_scan(self) -> None:
        """Morning scan — only on trading days. Must produce at least one suggestion."""
        now = datetime.now(ET)
        if not self._calendar.is_trading_day(now.date()):
            logger.info("Skipping morning scan — not a trading day")
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("morning_scan")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("morning_scan", "heartbeat_morning_scan")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": result.tools_called, "usage": result.usage},
            )

    async def _run_eod_review(self) -> None:
        """EOD review — only on trading days."""
        now = datetime.now(ET)
        if not self._calendar.is_trading_day(now.date()):
            logger.info("Skipping EOD review — not a trading day")
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("eod_review")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("eod_review", "heartbeat_eod_review")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": result.tools_called, "usage": result.usage},
            )

    async def _run_weekend_research(self) -> None:
        """Weekend research — only on weekends (Sat/Sun). No trade proposals."""
        now = datetime.now(ET)
        if now.weekday() < 5:  # Monday=0 through Friday=4
            return
        if not await self._check_auth():
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("weekend_research")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("research", "heartbeat_research")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={
                    "weekend": True,
                    "tools_called": result.tools_called,
                    "usage": result.usage,
                },
            )

    # ------------------------------------------------------------------
    # Schedule setup
    # ------------------------------------------------------------------

    def _setup_jobs(self) -> None:
        """Register all heartbeat jobs with APScheduler."""
        # --- Weekday jobs ---

        # Position check: interval, filtered by market hours in wrapper
        self._scheduler.add_job(
            self._run_position_check,
            IntervalTrigger(seconds=self._position_check_interval, timezone=ET),
            id="position_check",
            name="Position check (market hours)",
            replace_existing=True,
            max_instances=1,
        )

        # Watchlist scan: interval, filtered by trading day in wrapper
        self._scheduler.add_job(
            self._run_watchlist_scan,
            IntervalTrigger(seconds=self._watchlist_scan_interval, timezone=ET),
            id="watchlist_scan",
            name="Watchlist scan",
            replace_existing=True,
            max_instances=1,
        )

        # Morning scan: cron at specific time, Mon-Fri
        self._scheduler.add_job(
            self._run_morning_scan,
            CronTrigger(
                hour=self._morning_scan_time.hour,
                minute=self._morning_scan_time.minute,
                day_of_week="mon-fri",
                timezone=ET,
            ),
            id="morning_scan",
            name="Morning market scan",
            replace_existing=True,
            max_instances=1,
        )

        # EOD review: cron at specific time, Mon-Fri
        self._scheduler.add_job(
            self._run_eod_review,
            CronTrigger(
                hour=self._eod_review_time.hour,
                minute=self._eod_review_time.minute,
                day_of_week="mon-fri",
                timezone=ET,
            ),
            id="eod_review",
            name="End of day review",
            replace_existing=True,
            max_instances=1,
        )

        # --- Weekend job ---

        # Weekend research: interval, filtered by weekend in wrapper
        self._scheduler.add_job(
            self._run_weekend_research,
            IntervalTrigger(seconds=self._weekend_interval, timezone=ET),
            id="weekend_research",
            name="Weekend research",
            replace_existing=True,
            max_instances=1,
        )

    # ------------------------------------------------------------------
    # APScheduler event listeners
    # ------------------------------------------------------------------

    def _on_job_executed(self, event: SchedulerEvent) -> None:
        logger.debug(f"Heartbeat job '{event.job_id}' completed")

    def _on_job_error(self, event: SchedulerEvent) -> None:
        logger.error(f"Heartbeat job '{event.job_id}' error: {event.exception}")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the heartbeat scheduler."""
        if self._started:
            logger.warning("Heartbeat scheduler already started")
            return

        # Seed memory files on first run
        created = seed_memory_files()
        if created:
            logger.info(f"Seeded {len(created)} memory files: {created}")

        # Register all jobs
        self._setup_jobs()

        # Start APScheduler
        self._scheduler.start()
        self._started = True

        logger.info("Heartbeat scheduler started with APScheduler")
        logger.info(f"  Position check: every {self._position_check_interval}s (market hours)")
        logger.info(f"  Watchlist scan: every {self._watchlist_scan_interval}s (trading days)")
        logger.info(f"  Morning scan: {self._morning_scan_time.strftime('%H:%M')} ET (Mon-Fri)")
        logger.info(f"  EOD review: {self._eod_review_time.strftime('%H:%M')} ET (Mon-Fri)")
        logger.info(f"  Weekend research: every {self._weekend_interval}s (Sat-Sun)")

        # Log next run times
        for job in self._scheduler.get_jobs():
            if job.next_run_time:
                logger.info(f"  {job.id}: next run {job.next_run_time}")

    async def stop(self) -> None:
        """Stop the heartbeat scheduler gracefully."""
        if not self._started:
            return

        logger.info("Stopping heartbeat scheduler...")
        self._scheduler.shutdown(wait=True)
        self._started = False
        logger.info("Heartbeat scheduler stopped")

    # ------------------------------------------------------------------
    # Manual triggers
    # ------------------------------------------------------------------

    async def trigger_manual(self, schedule_type: str) -> bool:
        """Manually trigger a heartbeat cycle (for testing or ad-hoc)."""
        logger.info(f"Manual heartbeat trigger: {schedule_type}")
        try:
            result = await self._runner.run_cycle(schedule_type)
            return result is not None
        except Exception as e:
            logger.error(f"Manual trigger failed: {e}")
            return False

    def reset_circuit_breaker(self) -> None:
        """Manually reset the runner's circuit breaker."""
        self._runner._consecutive_failures = 0
        self._runner._circuit_open_until = None
        self._circuit_breaker_open = False
        logger.info("Circuit breaker reset")

    # ------------------------------------------------------------------
    # Status / Health
    # ------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._started

    def get_health(self) -> dict[str, Any]:
        """Return health data for /api/health and the status UI."""
        jobs_status = {}
        if self._started:
            for job in self._scheduler.get_jobs():
                jobs_status[job.id] = {
                    "name": job.name,
                    "next_run": (
                        job.next_run_time.isoformat() if job.next_run_time else None
                    ),
                }

        runner_status = self._runner.get_status()

        return {
            "is_running": self._started,
            "last_heartbeat_run": (
                self._last_heartbeat_run.isoformat()
                if self._last_heartbeat_run
                else None
            ),
            "circuit_breaker_status": (
                "open" if runner_status.get("circuit_breaker_open") else "closed"
            ),
            "consecutive_errors": runner_status.get("consecutive_failures", 0),
            "daily_api_spend": runner_status.get("daily_usage", {}).get(
                "estimated_cost_usd", 0
            ),
            "daily_suggestions": runner_status.get("daily_usage", {}).get(
                "suggestions_count", 0
            ),
            "jobs": jobs_status,
            "config": {
                "position_check_interval_s": self._position_check_interval,
                "watchlist_scan_interval_s": self._watchlist_scan_interval,
                "morning_scan_time": self._morning_scan_time.strftime("%H:%M"),
                "eod_review_time": self._eod_review_time.strftime("%H:%M"),
                "weekend_interval_s": self._weekend_interval,
            },
        }


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

_scheduler: HeartbeatScheduler | None = None


def get_heartbeat_scheduler() -> HeartbeatScheduler | None:
    """Get the global heartbeat scheduler instance."""
    return _scheduler


def set_heartbeat_scheduler(scheduler: HeartbeatScheduler | None) -> None:
    """Set the global heartbeat scheduler instance."""
    global _scheduler
    _scheduler = scheduler
