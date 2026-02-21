"""
Woden v2 — Heartbeat Scheduler

APScheduler-based background process that runs alongside FastAPI.
Manages all scheduled wake-ups with market calendar awareness.

Weekday (market hours):
  - position_check: every HEARTBEAT_POSITION_CHECK_INTERVAL seconds (default 900 / 15min)
  - watchlist_scan: fixed times HEARTBEAT_WATCHLIST_SCAN_TIMES (default "10,13,15" ET)
  - morning_scan: at HEARTBEAT_MORNING_SCAN time (default "09:30" ET)
  - eod_review: at HEARTBEAT_EOD_REVIEW time (default "16:15" ET)

Weekend:
  - weekend_research: Sat 10:00 ET + Sun 16:00 ET (2 sessions total)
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
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.jobstores.base import JobLookupError
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, SchedulerEvent

from backend.heartbeat.daily_tracker import DailyTracker
from backend.heartbeat.feed_publisher import (
    HEARTBEAT_SOURCES,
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
            "HEARTBEAT_POSITION_CHECK_INTERVAL", 900  # 15 minutes (was 60s)
        )
        self._morning_scan_time = _get_time("HEARTBEAT_MORNING_SCAN", "09:30")
        self._eod_review_time = _get_time("HEARTBEAT_EOD_REVIEW", "16:15")
        # Watchlist scan times (fixed schedule, not interval-based)
        self._watchlist_scan_times = os.getenv(
            "HEARTBEAT_WATCHLIST_SCAN_TIMES", "10,13,15"
        )

        # Health tracking
        self._last_heartbeat_run: datetime | None = None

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
                    # Don't call get_request_token() here — it overwrites
                    # _request_token on the shared singleton, breaking any
                    # in-progress user auth flow. The formatter handles
                    # authorize_url=None by telling the user to reply "reauth".
                    await self._notify_broker_disconnected(
                        "Token expired", authorize_url=None
                    )
                    return False

            return True
        except Exception as e:
            logger.debug(f"Auth check error (non-critical): {e}")
            return True

    # ------------------------------------------------------------------
    # Telegram broker-down notification
    # ------------------------------------------------------------------

    async def _notify_broker_disconnected(
        self, reason: str, authorize_url: str | None = None
    ) -> None:
        """Send a Telegram alert that the broker is unreachable."""
        try:
            from backend.main import app_state

            if app_state.alert_service is not None:
                await app_state.alert_service.alert_broker_disconnected(
                    reason=reason,
                    authorize_url=authorize_url,
                )
        except Exception as e:
            logger.debug(f"Could not send broker-down Telegram alert: {e}")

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
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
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
            source = HEARTBEAT_SOURCES.get("watchlist_scan", "heartbeat_watchlist_scan")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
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
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="morning_scan",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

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
                metadata={"tools_called": list(dict.fromkeys(result.tools_called)), "usage": result.usage},
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="eod_review",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

    async def _run_memory_tidy(self) -> None:
        """Memory tidy — runs Sunday evening after weekend research."""
        now = datetime.now(ET)
        if now.weekday() != 6:  # Sunday only
            return

        self._last_heartbeat_run = now
        result = await self._runner.run_cycle("memory_tidy")
        if result and result.response:
            source = HEARTBEAT_SOURCES.get("research", "heartbeat_research")
            await publish_heartbeat_message(
                content=result.response,
                source=source,
                metadata={
                    "memory_tidy": True,
                    "tools_called": list(dict.fromkeys(result.tools_called)),
                    "usage": result.usage,
                },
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
                    "tools_called": list(dict.fromkeys(result.tools_called)),
                    "usage": result.usage,
                },
            )
            # Forward to Telegram
            try:
                from backend.main import app_state
                if app_state.alert_service and result.response:
                    await app_state.alert_service.alert_heartbeat_summary(
                        schedule_type="weekend_research",
                        content=result.response,
                    )
            except Exception as e:
                logger.debug(f"Telegram forward failed (non-critical): {e}")

    # ------------------------------------------------------------------
    # Token keep-alive
    # ------------------------------------------------------------------

    async def _run_token_keepalive(self) -> None:
        """Proactively renew E*Trade token to prevent 2-hour inactivity expiry."""
        try:
            from backend.main import app_state

            if not app_state.broker_client or not app_state.broker_client.oauth_manager:
                return  # No broker configured

            token_info = await app_state.token_store.get_token_info()
            if not token_info or not token_info.get("exists"):
                return  # No tokens stored

            stored_tokens = await app_state.token_store.load_tokens()
            if not stored_tokens:
                return

            app_state.broker_client.oauth_manager.set_tokens(stored_tokens)
            renewed = await app_state.broker_client.oauth_manager.renew_access_token()
            await app_state.token_store.save_tokens(renewed)

            # Broadcast success
            if app_state.websocket_manager:
                await app_state.websocket_manager.broadcast_event("auth_status", {
                    "status": "connected",
                    "expires_at": renewed.expires_at.isoformat() if renewed.expires_at else None,
                })
            logger.info(f"Token keep-alive: renewed, expires {renewed.expires_at}")

        except Exception as e:
            logger.warning(f"Token keep-alive failed (likely midnight expiry): {e}")
            # Token is dead — broadcast expiry so frontend shows auth banner
            # Don't call get_request_token() here — it overwrites the shared
            # singleton's _request_token, breaking any in-progress user auth.
            try:
                from backend.main import app_state
                if app_state.websocket_manager:
                    await app_state.websocket_manager.broadcast_event("auth_status", {
                        "status": "expired",
                        "needs_reauth": True,
                        "authorize_url": None,
                    })
            except Exception:
                pass

            await self._notify_broker_disconnected(
                f"Token renewal failed: {e}",
                authorize_url=None,
            )

    # ------------------------------------------------------------------
    # Schedule setup
    # ------------------------------------------------------------------

    def _setup_jobs(self) -> None:
        """Register all heartbeat jobs with APScheduler."""
        # --- Weekday jobs ---

        # Position check: Mon-Fri 9:00-15:59 ET (guards still catch holidays/pre-open)
        self._scheduler.add_job(
            self._run_position_check,
            CronTrigger(
                day_of_week="mon-fri",
                hour="9-15",
                minute=f"*/{max(1, self._position_check_interval // 60)}",
                timezone=ET,
            ),
            id="position_check",
            name="Position check (market hours)",
            replace_existing=True,
            max_instances=1,
        )

        # Watchlist scan: Mon-Fri at fixed times (default 10:00, 13:00, 15:00 ET)
        self._scheduler.add_job(
            self._run_watchlist_scan,
            CronTrigger(
                day_of_week="mon-fri",
                hour=self._watchlist_scan_times,
                minute="0",
                timezone=ET,
            ),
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

        # --- Token keep-alive: every 90 min, all days ---
        self._scheduler.add_job(
            self._run_token_keepalive,
            "interval",
            minutes=90,
            id="token_keepalive",
            name="Token keep-alive",
            replace_existing=True,
            max_instances=1,
        )

        # --- Weekend jobs ---

        # Saturday morning research
        self._scheduler.add_job(
            self._run_weekend_research,
            CronTrigger(
                day_of_week="sat",
                hour="10",
                minute="0",
                timezone=ET,
            ),
            id="weekend_research_sat",
            name="Weekend research (Saturday)",
            replace_existing=True,
            max_instances=1,
        )

        # Sunday evening research (prep for the week)
        self._scheduler.add_job(
            self._run_weekend_research,
            CronTrigger(
                day_of_week="sun",
                hour="16",
                minute="0",
                timezone=ET,
            ),
            id="weekend_research_sun",
            name="Weekend research (Sunday)",
            replace_existing=True,
            max_instances=1,
        )

        # Memory tidy: Sunday 18:00 ET (after weekend research)
        self._scheduler.add_job(
            self._run_memory_tidy,
            CronTrigger(
                day_of_week="sun",
                hour="18",
                minute="0",
                timezone=ET,
            ),
            id="memory_tidy",
            name="Weekly memory tidy",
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
        logger.info(f"  Position check: every {self._position_check_interval // 60}min Mon-Fri 9-16 ET")
        logger.info(f"  Watchlist scan: {self._watchlist_scan_times}:00 ET Mon-Fri")
        logger.info(f"  Morning scan: {self._morning_scan_time.strftime('%H:%M')} ET (Mon-Fri)")
        logger.info(f"  EOD review: {self._eod_review_time.strftime('%H:%M')} ET (Mon-Fri)")
        logger.info(f"  Weekend research: Sat 10:00 + Sun 16:00 ET")
        logger.info(f"  Memory tidy: Sun 18:00 ET")
        logger.info(f"  Token keep-alive: every 90min (all days)")

        # Reload custom jobs persisted before this restart
        try:
            self.load_custom_jobs_on_startup()
        except Exception as e:
            logger.warning(f"Custom jobs reload failed (non-critical): {e}")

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

    # ------------------------------------------------------------------
    # Custom job management
    # ------------------------------------------------------------------

    def add_custom_job(self, job: Any) -> None:
        """Register an approved custom job with APScheduler."""
        from backend.heartbeat.custom_jobs import get_custom_job_store

        async def _run_custom() -> None:
            if not await self._check_auth():
                return
            result = await self._runner.run_cycle(job.schedule_type)
            if result and result.response:
                source = HEARTBEAT_SOURCES.get(job.schedule_type, f"heartbeat_{job.schedule_type}")
                await publish_heartbeat_message(
                    content=result.response,
                    source=source,
                    metadata={
                        "tools_called": list(dict.fromkeys(result.tools_called)),
                        "usage": result.usage,
                        "custom_job_id": job.id,
                        "custom_job_label": job.label,
                    },
                )
            # Increment runs; auto-remove if max_runs reached or trigger=once
            store = get_custom_job_store()
            runs = store.increment_runs(job.id)
            if job.trigger == "once" or (job.max_runs and runs >= job.max_runs):
                self.remove_custom_job(job.id)

        # Build trigger
        run_at_dt = job.run_at_datetime() if hasattr(job, "run_at_datetime") else None

        if job.trigger == "once" and run_at_dt:
            trigger = DateTrigger(run_date=run_at_dt, timezone=ET)
        elif job.trigger == "interval" and job.interval_minutes:
            trigger = IntervalTrigger(minutes=job.interval_minutes, timezone=ET)
        else:
            logger.error(f"Cannot build trigger for custom job {job.id[:8]}: trigger={job.trigger}")
            return

        apscheduler_id = f"custom_{job.id}"
        self._scheduler.add_job(
            _run_custom,
            trigger,
            id=apscheduler_id,
            name=f"Custom: {job.label or job.schedule_type}",
            replace_existing=True,
            max_instances=1,
        )
        get_custom_job_store().mark_active(job.id)
        logger.info(
            f"Custom job registered: {apscheduler_id[:16]} "
            f"({job.schedule_type} / {job.trigger})"
        )

    def remove_custom_job(self, job_id: str) -> bool:
        """Remove a custom job from APScheduler."""
        apscheduler_id = f"custom_{job_id}"
        try:
            self._scheduler.remove_job(apscheduler_id)
            logger.info(f"Custom job removed from scheduler: {apscheduler_id[:20]}")
            return True
        except JobLookupError:
            logger.debug(f"Custom job not found in scheduler: {apscheduler_id[:20]}")
            return False

    def load_custom_jobs_on_startup(self) -> None:
        """Reload approved/active custom jobs from CustomJobStore on restart."""
        from backend.heartbeat.custom_jobs import get_custom_job_store

        store = get_custom_job_store()
        loaded = 0
        expired = 0

        for job in store.list_active():
            now = datetime.now(ET)
            if job.trigger == "once":
                run_at_dt = job.run_at_datetime()
                if run_at_dt and run_at_dt > now:
                    self.add_custom_job(job)
                    loaded += 1
                else:
                    store.cancel(job.id)
                    expired += 1
            elif job.trigger == "interval":
                if job.max_runs is None or job.runs_completed < job.max_runs:
                    self.add_custom_job(job)
                    loaded += 1
                else:
                    store.cancel(job.id)
                    expired += 1

        if loaded or expired:
            logger.info(
                f"Custom jobs on startup: {loaded} reloaded, {expired} expired/cancelled"
            )

    # ------------------------------------------------------------------
    # Manual triggers
    # ------------------------------------------------------------------

    async def trigger_manual(self, schedule_type: str) -> bool:
        """Manually trigger a heartbeat cycle (for testing or ad-hoc)."""
        logger.info(f"Manual heartbeat trigger: {schedule_type}")
        try:
            result = await self._runner.run_cycle(schedule_type)
            if result and result.response:
                source = HEARTBEAT_SOURCES.get(schedule_type, f"heartbeat_{schedule_type}")
                await publish_heartbeat_message(
                    content=result.response,
                    source=source,
                    metadata={
                        "tools_called": list(dict.fromkeys(result.tools_called)),
                        "usage": result.usage,
                    },
                )
            return result is not None
        except Exception as e:
            logger.error(f"Manual trigger failed: {e}")
            return False

    def reset_circuit_breaker(self) -> None:
        """Manually reset the runner's circuit breaker."""
        self._runner.reset_circuit_breaker()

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
                "watchlist_scan_times": self._watchlist_scan_times,
                "morning_scan_time": self._morning_scan_time.strftime("%H:%M"),
                "eod_review_time": self._eod_review_time.strftime("%H:%M"),
                "weekend_research": "Sat 10:00, Sun 16:00",
                "memory_tidy": "Sun 18:00",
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
