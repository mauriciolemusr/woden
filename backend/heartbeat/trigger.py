"""
Woden v2 - Heartbeat Trigger Abstraction

Defines the trigger interface that decouples HOW the heartbeat fires
from WHAT happens when it fires.

Phase 1: TimerTrigger — cron-like scheduled intervals (current)
Phase 2: EventTrigger — market events, price alerts, news (future)
Phase 3: ContinuousTrigger — always-on autonomous loop (future)

The pipeline: trigger.fire() -> context_builder -> agent call

To add a new trigger source in phase 2, implement BaseTrigger and
register it with the HeartbeatScheduler. The runner and feed_publisher
stay exactly the same — only the trigger source changes.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Coroutine

logger = logging.getLogger("woden.heartbeat")


class TriggerType(str, Enum):
    """Types of heartbeat triggers."""
    MORNING_SCAN = "morning_scan"
    POSITION_CHECK = "position_check"
    EOD_REVIEW = "eod_review"
    RESEARCH = "research"
    DAILY_SUGGESTION = "daily_suggestion"
    MANUAL = "manual"


@dataclass
class TriggerEvent:
    """
    Payload passed from a trigger to the heartbeat runner.

    Contains everything the runner needs to decide what to do
    and build context for the agent call.
    """
    trigger_type: TriggerType
    fired_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)
    source: str = "timer"  # "timer", "event", "manual", etc.


# Type alias for the callback the runner provides
HeartbeatCallback = Callable[[TriggerEvent], Coroutine[Any, Any, None]]


class BaseTrigger(ABC):
    """
    Abstract base class for heartbeat triggers.

    A trigger is responsible for deciding WHEN to fire.
    It calls the registered callback with a TriggerEvent
    when it's time for the heartbeat runner to act.

    Subclasses must implement:
        - start(): Begin watching for trigger conditions
        - stop(): Clean up and stop watching
        - fire(): Execute the trigger (call the callback)

    The separation means:
        - Phase 1: TimerTrigger fires on a schedule
        - Phase 2: EventTrigger fires on market events
        - Phase 3: ContinuousTrigger fires in a tight loop
        - The runner code never changes.
    """

    def __init__(self, callback: HeartbeatCallback) -> None:
        self._callback = callback
        self._is_running = False
        self._fire_count = 0
        self._last_fired: datetime | None = None

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def fire_count(self) -> int:
        return self._fire_count

    @property
    def last_fired(self) -> datetime | None:
        return self._last_fired

    async def fire(self, trigger_type: TriggerType, metadata: dict[str, Any] | None = None) -> None:
        """
        Execute the trigger — calls the registered heartbeat callback.

        Args:
            trigger_type: What kind of heartbeat this is.
            metadata: Optional context about why this fired.
        """
        event = TriggerEvent(
            trigger_type=trigger_type,
            metadata=metadata or {},
            source=self._source_name(),
        )
        self._fire_count += 1
        self._last_fired = datetime.now(timezone.utc)

        logger.info(f"Trigger fired: {trigger_type.value} (source={event.source}, count={self._fire_count})")

        try:
            await self._callback(event)
        except Exception as e:
            logger.error(f"Heartbeat callback failed for {trigger_type.value}: {e}")

    @abstractmethod
    async def start(self) -> None:
        """Start the trigger. Called during application startup."""
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Stop the trigger. Called during application shutdown."""
        ...

    def _source_name(self) -> str:
        """Return the source identifier for this trigger type."""
        return "base"

    def get_status(self) -> dict[str, Any]:
        """Return trigger status for health checks."""
        return {
            "source": self._source_name(),
            "is_running": self._is_running,
            "fire_count": self._fire_count,
            "last_fired": self._last_fired.isoformat() if self._last_fired else None,
        }


class TimerTrigger(BaseTrigger):
    """
    Phase 1 trigger: fires heartbeats on a fixed schedule.

    Uses asyncio tasks with sleep intervals. This is the simplest
    trigger — it just runs on a timer. Good enough for phase 1
    where we want morning scans, position checks, and EOD reviews
    at predictable times.

    Schedule (configurable):
        - Position check: every 15 minutes during market hours
        - Morning scan: once at market open
        - EOD review: once at market close
        - Daily suggestion: once per day (during morning scan)
    """

    def __init__(
        self,
        callback: HeartbeatCallback,
        position_check_interval: int = 900,  # 15 minutes
        heartbeat_interval: int = 300,  # 5 minutes base loop
    ) -> None:
        super().__init__(callback)
        self._position_check_interval = position_check_interval
        self._heartbeat_interval = heartbeat_interval
        self._task: asyncio.Task | None = None
        self._next_scheduled_run: datetime | None = None

    @property
    def next_scheduled_run(self) -> datetime | None:
        return self._next_scheduled_run

    async def start(self) -> None:
        """Start the timer loop."""
        if self._is_running:
            logger.warning("TimerTrigger already running")
            return
        self._is_running = True
        self._task = asyncio.create_task(self._loop())
        logger.info(
            f"TimerTrigger started (heartbeat every {self._heartbeat_interval}s, "
            f"position check every {self._position_check_interval}s)"
        )

    async def stop(self) -> None:
        """Stop the timer loop."""
        self._is_running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("TimerTrigger stopped")

    async def _loop(self) -> None:
        """
        Main timer loop.

        Runs at the base heartbeat interval. On each tick, determines
        which trigger types should fire based on market hours and
        time-since-last-check.
        """
        last_position_check = datetime.min.replace(tzinfo=timezone.utc)
        morning_scan_done_today: str | None = None
        eod_review_done_today: str | None = None

        while self._is_running:
            try:
                now = datetime.now(timezone.utc)
                today_str = now.strftime("%Y-%m-%d")
                self._next_scheduled_run = datetime.fromtimestamp(
                    now.timestamp() + self._heartbeat_interval, tz=timezone.utc
                )

                # Check if market is open (import from runner when available)
                market_open = _is_market_hours(now)

                if market_open:
                    # Morning scan — once per day at start of market hours
                    if morning_scan_done_today != today_str:
                        await self.fire(TriggerType.MORNING_SCAN)
                        await self.fire(TriggerType.DAILY_SUGGESTION)
                        morning_scan_done_today = today_str

                    # Position check — every N seconds during market hours
                    elapsed = (now - last_position_check).total_seconds()
                    if elapsed >= self._position_check_interval:
                        await self.fire(TriggerType.POSITION_CHECK)
                        last_position_check = now

                # EOD review — once per day after market close
                if not market_open and eod_review_done_today != today_str:
                    # Only fire EOD if market was open today (weekday check)
                    if now.weekday() < 5:  # Mon-Fri
                        hour_utc = now.hour
                        # After ~4:30 PM ET (21:30 UTC) and before midnight
                        if hour_utc >= 21:
                            await self.fire(TriggerType.EOD_REVIEW)
                            eod_review_done_today = today_str

                await asyncio.sleep(self._heartbeat_interval)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"TimerTrigger loop error: {e}")
                await asyncio.sleep(self._heartbeat_interval)

    def _source_name(self) -> str:
        return "timer"

    def get_status(self) -> dict[str, Any]:
        status = super().get_status()
        status["next_scheduled_run"] = (
            self._next_scheduled_run.isoformat() if self._next_scheduled_run else None
        )
        status["position_check_interval_s"] = self._position_check_interval
        status["heartbeat_interval_s"] = self._heartbeat_interval
        return status


class ManualTrigger(BaseTrigger):
    """
    Manual trigger for testing and ad-hoc heartbeat invocations.

    Not scheduled — fires only when explicitly called via API or CLI.
    """

    async def start(self) -> None:
        self._is_running = True
        logger.info("ManualTrigger ready")

    async def stop(self) -> None:
        self._is_running = False
        logger.info("ManualTrigger stopped")

    def _source_name(self) -> str:
        return "manual"


def _is_market_hours(now: datetime) -> bool:
    """
    Simple market hours check (NYSE: 9:30 AM - 4:00 PM ET).

    Uses UTC offsets. ET is UTC-5 (EST) or UTC-4 (EDT).
    For simplicity, uses a broad window that covers both.
    Market open: ~14:30 UTC (9:30 ET), close: ~21:00 UTC (4:00 PM ET)
    """
    if now.weekday() >= 5:  # Saturday/Sunday
        return False

    hour_utc = now.hour
    minute_utc = now.minute

    # Broad window: 13:30 UTC to 21:00 UTC covers both EST and EDT
    if hour_utc < 13 or hour_utc >= 21:
        return False
    if hour_utc == 13 and minute_utc < 30:
        return False

    return True
