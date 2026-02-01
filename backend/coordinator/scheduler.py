"""
Woden Trading Assistant - Cron Scheduler

This module implements the task scheduler using APScheduler for:
- 9:25 AM ET: Market preparation (pre-market analysis)
- 4:00 PM ET: Daily summary generation
- Friday 5:00 PM ET: Weekly reflection and persona evolution

Integrates with TradingSession model to track session lifecycle and statistics.
"""

import asyncio
import logging
from datetime import datetime, time
from typing import Any, Callable, Coroutine, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, SchedulerEvent

logger = logging.getLogger(__name__)

# Eastern Time zone for market hours
ET = ZoneInfo("America/New_York")


class ScheduledTask:
    """Represents a scheduled task with its configuration."""

    def __init__(
        self,
        name: str,
        func: Callable[..., Coroutine[Any, Any, Any]],
        trigger: CronTrigger,
        description: str,
        enabled: bool = True,
    ):
        self.name = name
        self.func = func
        self.trigger = trigger
        self.description = description
        self.enabled = enabled
        self.last_run: Optional[datetime] = None
        self.last_result: Optional[str] = None
        self.run_count: int = 0
        self.error_count: int = 0


class WodenScheduler:
    """
    Manages scheduled tasks for the Woden trading system.

    Schedules:
    - Market Prep: 9:25 AM ET on trading days
    - Daily Summary: 4:00 PM ET on trading days
    - Weekly Reflection: 5:00 PM ET on Fridays

    Integrates with TradingSession model to track session lifecycle.
    """

    def __init__(self):
        self._scheduler = AsyncIOScheduler(timezone=ET)
        self._tasks: dict[str, ScheduledTask] = {}
        self._started = False
        self._market_calendar: Optional[Any] = None

        # Callback functions - set by the coordinator
        self._on_market_prep: Optional[Callable[..., Coroutine[Any, Any, Any]]] = None
        self._on_daily_summary: Optional[Callable[..., Coroutine[Any, Any, Any]]] = None
        self._on_weekly_reflection: Optional[Callable[..., Coroutine[Any, Any, Any]]] = None

        # Current trading session ID
        self._current_session_id: Optional[UUID] = None

        # Database session factory (set by caller)
        self._db_session_factory: Optional[Callable] = None

        # Register event listeners
        self._scheduler.add_listener(self._on_job_executed, EVENT_JOB_EXECUTED)
        self._scheduler.add_listener(self._on_job_error, EVENT_JOB_ERROR)

    def set_db_session_factory(self, factory: Callable) -> None:
        """Set the database session factory for session persistence."""
        self._db_session_factory = factory

    def set_market_calendar(self, calendar: Any) -> None:
        """Set the market calendar for trading day checks."""
        self._market_calendar = calendar

    def register_market_prep_handler(
        self, handler: Callable[..., Coroutine[Any, Any, Any]]
    ) -> None:
        """Register handler for market preparation task."""
        self._on_market_prep = handler

    def register_daily_summary_handler(
        self, handler: Callable[..., Coroutine[Any, Any, Any]]
    ) -> None:
        """Register handler for daily summary task."""
        self._on_daily_summary = handler

    def register_weekly_reflection_handler(
        self, handler: Callable[..., Coroutine[Any, Any, Any]]
    ) -> None:
        """Register handler for weekly reflection task."""
        self._on_weekly_reflection = handler

    async def _market_prep_task(self) -> None:
        """Execute market preparation at 9:25 AM ET."""
        if not await self._is_trading_day():
            logger.info("Skipping market prep - not a trading day")
            return

        logger.info("Starting market preparation task")
        if self._on_market_prep:
            try:
                await self._on_market_prep()
                logger.info("Market preparation completed successfully")
            except Exception as e:
                logger.error(f"Market preparation failed: {e}")
                raise
        else:
            logger.warning("No market prep handler registered")

    async def _daily_summary_task(self) -> None:
        """Generate daily summary at 4:00 PM ET."""
        if not await self._is_trading_day():
            logger.info("Skipping daily summary - not a trading day")
            return

        logger.info("Starting daily summary task")
        if self._on_daily_summary:
            try:
                await self._on_daily_summary()
                logger.info("Daily summary completed successfully")
            except Exception as e:
                logger.error(f"Daily summary failed: {e}")
                raise
        else:
            logger.warning("No daily summary handler registered")

    async def _weekly_reflection_task(self) -> None:
        """Execute weekly reflection at 5:00 PM ET on Fridays."""
        logger.info("Starting weekly reflection task")
        if self._on_weekly_reflection:
            try:
                await self._on_weekly_reflection()
                logger.info("Weekly reflection completed successfully")
            except Exception as e:
                logger.error(f"Weekly reflection failed: {e}")
                raise
        else:
            logger.warning("No weekly reflection handler registered")

    async def _is_trading_day(self) -> bool:
        """Check if today is a trading day using market calendar."""
        if self._market_calendar is None:
            # Default to weekdays if no calendar is set
            today = datetime.now(ET).date()
            return today.weekday() < 5  # Monday = 0, Friday = 4

        # Use the market calendar if available
        try:
            return await self._market_calendar.is_trading_day()
        except Exception as e:
            logger.warning(f"Error checking trading day: {e}, defaulting to weekday check")
            today = datetime.now(ET).date()
            return today.weekday() < 5

    def _on_job_executed(self, event: SchedulerEvent) -> None:
        """Handle successful job execution."""
        job_id = event.job_id
        if job_id in self._tasks:
            task = self._tasks[job_id]
            task.last_run = datetime.now(ET)
            task.run_count += 1
            task.last_result = "success"
            logger.info(f"Scheduled task '{job_id}' executed successfully (run #{task.run_count})")

    def _on_job_error(self, event: SchedulerEvent) -> None:
        """Handle job execution error."""
        job_id = event.job_id
        if job_id in self._tasks:
            task = self._tasks[job_id]
            task.last_run = datetime.now(ET)
            task.error_count += 1
            task.last_result = f"error: {event.exception}"
            logger.error(f"Scheduled task '{job_id}' failed: {event.exception}")

    def _setup_default_tasks(self) -> None:
        """Set up the default scheduled tasks."""
        # Market Prep: 9:25 AM ET, Monday-Friday
        market_prep = ScheduledTask(
            name="market_prep",
            func=self._market_prep_task,
            trigger=CronTrigger(
                hour=9,
                minute=25,
                day_of_week="mon-fri",
                timezone=ET,
            ),
            description="Pre-market analysis and opportunity scanning",
        )
        self._add_task(market_prep)

        # Daily Summary: 4:00 PM ET, Monday-Friday
        daily_summary = ScheduledTask(
            name="daily_summary",
            func=self._daily_summary_task,
            trigger=CronTrigger(
                hour=16,
                minute=0,
                day_of_week="mon-fri",
                timezone=ET,
            ),
            description="End of day trading summary and analysis",
        )
        self._add_task(daily_summary)

        # Weekly Reflection: 5:00 PM ET, Friday only
        weekly_reflection = ScheduledTask(
            name="weekly_reflection",
            func=self._weekly_reflection_task,
            trigger=CronTrigger(
                hour=17,
                minute=0,
                day_of_week="fri",
                timezone=ET,
            ),
            description="Weekly performance review and persona evolution",
        )
        self._add_task(weekly_reflection)

    def _add_task(self, task: ScheduledTask) -> None:
        """Add a task to the scheduler."""
        self._tasks[task.name] = task
        if task.enabled:
            self._scheduler.add_job(
                task.func,
                trigger=task.trigger,
                id=task.name,
                name=task.description,
                replace_existing=True,
            )
            logger.info(f"Scheduled task: {task.name} - {task.description}")

    def add_custom_task(
        self,
        name: str,
        func: Callable[..., Coroutine[Any, Any, Any]],
        trigger: CronTrigger,
        description: str,
    ) -> None:
        """Add a custom scheduled task."""
        task = ScheduledTask(
            name=name,
            func=func,
            trigger=trigger,
            description=description,
        )
        self._add_task(task)

    def remove_task(self, name: str) -> bool:
        """Remove a scheduled task."""
        if name in self._tasks:
            self._scheduler.remove_job(name)
            del self._tasks[name]
            logger.info(f"Removed scheduled task: {name}")
            return True
        return False

    def enable_task(self, name: str) -> bool:
        """Enable a scheduled task."""
        if name in self._tasks:
            task = self._tasks[name]
            if not task.enabled:
                task.enabled = True
                self._scheduler.add_job(
                    task.func,
                    trigger=task.trigger,
                    id=task.name,
                    name=task.description,
                    replace_existing=True,
                )
                logger.info(f"Enabled scheduled task: {name}")
            return True
        return False

    def disable_task(self, name: str) -> bool:
        """Disable a scheduled task."""
        if name in self._tasks:
            task = self._tasks[name]
            if task.enabled:
                task.enabled = False
                self._scheduler.remove_job(name)
                logger.info(f"Disabled scheduled task: {name}")
            return True
        return False

    def get_task_status(self, name: str) -> Optional[dict[str, Any]]:
        """Get the status of a scheduled task."""
        if name not in self._tasks:
            return None

        task = self._tasks[name]
        job = self._scheduler.get_job(name)

        return {
            "name": task.name,
            "description": task.description,
            "enabled": task.enabled,
            "last_run": task.last_run.isoformat() if task.last_run else None,
            "last_result": task.last_result,
            "run_count": task.run_count,
            "error_count": task.error_count,
            "next_run": job.next_run_time.isoformat() if job and job.next_run_time else None,
        }

    def get_all_tasks_status(self) -> list[dict[str, Any]]:
        """Get status of all scheduled tasks."""
        return [
            self.get_task_status(name)
            for name in self._tasks
            if self.get_task_status(name) is not None
        ]

    async def trigger_task_now(self, name: str) -> bool:
        """Manually trigger a task to run immediately."""
        if name not in self._tasks:
            logger.warning(f"Cannot trigger unknown task: {name}")
            return False

        task = self._tasks[name]
        logger.info(f"Manually triggering task: {name}")
        try:
            await task.func()
            return True
        except Exception as e:
            logger.error(f"Manual trigger of task '{name}' failed: {e}")
            return False

    async def start(self) -> None:
        """Start the scheduler and create a new trading session."""
        if self._started:
            logger.warning("Scheduler already started")
            return

        self._setup_default_tasks()
        self._scheduler.start()
        self._started = True
        logger.info("Woden scheduler started")

        # Create a new trading session
        await self._start_trading_session()

        # Log next run times for all tasks
        for name, task in self._tasks.items():
            job = self._scheduler.get_job(name)
            if job and job.next_run_time:
                logger.info(f"  {name}: next run at {job.next_run_time}")

    async def stop(self) -> None:
        """Stop the scheduler gracefully and end the trading session."""
        if not self._started:
            return

        logger.info("Stopping Woden scheduler...")

        # End the current trading session
        await self._end_trading_session()

        self._scheduler.shutdown(wait=True)
        self._started = False
        logger.info("Woden scheduler stopped")

    async def _start_trading_session(self) -> None:
        """Create a new trading session in the database."""
        if self._db_session_factory is None:
            logger.warning("No database session factory set, skipping session creation")
            return

        try:
            from backend.db.models import TradingSessionModel
            from backend.config import ConfigManager

            config = ConfigManager()
            mode = config.get_trading_mode()

            async with self._db_session_factory() as db:
                session = TradingSessionModel(
                    mode=mode,
                    stats={
                        "proposals_generated": 0,
                        "proposals_confirmed": 0,
                        "proposals_rejected": 0,
                        "proposals_expired": 0,
                        "trades_executed": 0,
                        "total_pnl": 0.0,
                        "win_count": 0,
                        "loss_count": 0,
                    },
                    tasks_executed=[],
                )
                db.add(session)
                await db.commit()
                await db.refresh(session)
                self._current_session_id = session.id
                logger.info(f"Started trading session: {session.id}")

        except Exception as e:
            logger.error(f"Failed to create trading session: {e}")

    async def _end_trading_session(self) -> None:
        """End the current trading session in the database."""
        if self._db_session_factory is None or self._current_session_id is None:
            return

        try:
            from sqlalchemy import select
            from backend.db.models import TradingSessionModel

            async with self._db_session_factory() as db:
                result = await db.execute(
                    select(TradingSessionModel).where(
                        TradingSessionModel.id == self._current_session_id
                    )
                )
                session = result.scalar_one_or_none()

                if session:
                    session.end_time = datetime.now(ET)
                    await db.commit()
                    logger.info(f"Ended trading session: {session.id}")

            self._current_session_id = None

        except Exception as e:
            logger.error(f"Failed to end trading session: {e}")

    async def record_task_execution(
        self,
        task_name: str,
        result: str,
        duration_ms: Optional[int] = None,
    ) -> None:
        """Record a task execution in the current trading session."""
        if self._db_session_factory is None or self._current_session_id is None:
            return

        try:
            from sqlalchemy import select
            from backend.db.models import TradingSessionModel

            async with self._db_session_factory() as db:
                result_row = await db.execute(
                    select(TradingSessionModel).where(
                        TradingSessionModel.id == self._current_session_id
                    )
                )
                session = result_row.scalar_one_or_none()

                if session:
                    session.add_task_execution(task_name, result, duration_ms)
                    await db.commit()

        except Exception as e:
            logger.error(f"Failed to record task execution: {e}")

    async def update_session_stats(self, stat_updates: dict[str, Any]) -> None:
        """Update statistics in the current trading session."""
        if self._db_session_factory is None or self._current_session_id is None:
            return

        try:
            from sqlalchemy import select
            from backend.db.models import TradingSessionModel

            async with self._db_session_factory() as db:
                result = await db.execute(
                    select(TradingSessionModel).where(
                        TradingSessionModel.id == self._current_session_id
                    )
                )
                session = result.scalar_one_or_none()

                if session:
                    for key, value in stat_updates.items():
                        session.update_stat(key, value)
                    await db.commit()

        except Exception as e:
            logger.error(f"Failed to update session stats: {e}")

    async def increment_session_stat(self, stat_name: str, amount: int = 1) -> None:
        """Increment a statistic in the current trading session."""
        if self._db_session_factory is None or self._current_session_id is None:
            return

        try:
            from sqlalchemy import select
            from backend.db.models import TradingSessionModel

            async with self._db_session_factory() as db:
                result = await db.execute(
                    select(TradingSessionModel).where(
                        TradingSessionModel.id == self._current_session_id
                    )
                )
                session = result.scalar_one_or_none()

                if session:
                    session.increment_stat(stat_name, amount)
                    await db.commit()

        except Exception as e:
            logger.error(f"Failed to increment session stat: {e}")

    @property
    def current_session_id(self) -> Optional[UUID]:
        """Get the current trading session ID."""
        return self._current_session_id

    @property
    def is_running(self) -> bool:
        """Check if the scheduler is running."""
        return self._started and self._scheduler.running


# Global scheduler instance
_scheduler: Optional[WodenScheduler] = None


def get_scheduler() -> WodenScheduler:
    """Get or create the global scheduler instance."""
    global _scheduler
    if _scheduler is None:
        _scheduler = WodenScheduler()
    return _scheduler


async def shutdown_scheduler() -> None:
    """Shutdown the global scheduler."""
    global _scheduler
    if _scheduler is not None:
        await _scheduler.stop()
        _scheduler = None
