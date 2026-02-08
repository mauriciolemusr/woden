"""
Woden v2 - Heartbeat Scheduler

Top-level orchestrator that wires triggers to the heartbeat runner.
This is what main.py imports and starts/stops during lifespan.

The scheduler:
1. Creates a TimerTrigger (phase 1)
2. When the trigger fires, delegates to the heartbeat runner
3. Publishes results to the living feed via feed_publisher
4. Tracks health metrics for /api/health
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from backend.heartbeat.feed_publisher import (
    HEARTBEAT_SOURCES,
    publish_heartbeat_error,
    publish_heartbeat_message,
    publish_heartbeat_results,
)
from backend.heartbeat.trigger import (
    ManualTrigger,
    TimerTrigger,
    TriggerEvent,
    TriggerType,
)

logger = logging.getLogger("woden.heartbeat")


class HeartbeatScheduler:
    """
    Manages the heartbeat lifecycle: triggers, execution, and health.

    Usage:
        scheduler = HeartbeatScheduler()
        await scheduler.start()
        ...
        await scheduler.stop()
    """

    def __init__(
        self,
        position_check_interval: int = 900,
        heartbeat_interval: int = 300,
    ) -> None:
        self._timer_trigger = TimerTrigger(
            callback=self._on_trigger,
            position_check_interval=position_check_interval,
            heartbeat_interval=heartbeat_interval,
        )
        self._manual_trigger = ManualTrigger(callback=self._on_trigger)

        # Health tracking
        self._is_running = False
        self._last_heartbeat_run: datetime | None = None
        self._daily_suggestion_count = 0
        self._daily_suggestion_date: str | None = None
        self._circuit_breaker_open = False
        self._consecutive_errors = 0
        self._max_consecutive_errors = 5
        self._daily_api_spend: float = 0.0

    @property
    def is_running(self) -> bool:
        return self._is_running

    async def start(self) -> None:
        """Start the heartbeat scheduler."""
        if self._is_running:
            logger.warning("HeartbeatScheduler already running")
            return
        self._is_running = True
        await self._timer_trigger.start()
        await self._manual_trigger.start()
        logger.info("HeartbeatScheduler started")

    async def stop(self) -> None:
        """Stop the heartbeat scheduler cleanly."""
        self._is_running = False
        await self._timer_trigger.stop()
        await self._manual_trigger.stop()
        logger.info("HeartbeatScheduler stopped")

    async def trigger_manual(self, trigger_type: TriggerType) -> None:
        """Manually trigger a heartbeat (for testing or ad-hoc requests)."""
        await self._manual_trigger.fire(trigger_type, {"manual": True})

    async def _on_trigger(self, event: TriggerEvent) -> None:
        """
        Handle a trigger event. This is the callback registered with triggers.

        Runs the appropriate heartbeat action and publishes results.
        """
        if self._circuit_breaker_open:
            logger.warning(
                f"Circuit breaker OPEN — skipping {event.trigger_type.value} "
                f"(errors={self._consecutive_errors})"
            )
            return

        self._last_heartbeat_run = datetime.now(timezone.utc)

        try:
            await self._execute_heartbeat(event)
            self._consecutive_errors = 0
        except Exception as e:
            self._consecutive_errors += 1
            logger.error(
                f"Heartbeat execution failed ({self._consecutive_errors}/"
                f"{self._max_consecutive_errors}): {e}"
            )

            source = HEARTBEAT_SOURCES.get(event.trigger_type.value, event.trigger_type.value)
            await publish_heartbeat_error(source, str(e))

            if self._consecutive_errors >= self._max_consecutive_errors:
                self._circuit_breaker_open = True
                logger.critical(
                    f"Circuit breaker OPENED after {self._consecutive_errors} "
                    f"consecutive errors. Heartbeat paused."
                )

    async def _execute_heartbeat(self, event: TriggerEvent) -> None:
        """
        Execute the heartbeat action for a given trigger type.

        In phase 1, this calls the runner (built by HB-Core agent).
        The runner invokes Claude with tool_use to analyze market data.
        Until the runner is wired, we publish a status message.
        """
        source = HEARTBEAT_SOURCES.get(event.trigger_type.value, event.trigger_type.value)

        # Track daily suggestion count
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._daily_suggestion_date != today:
            self._daily_suggestion_count = 0
            self._daily_suggestion_date = today

        try:
            # Import runner (built by HB-Core agent in tasks 3.1-3.5)
            from backend.heartbeat.runner import run_heartbeat

            result = await run_heartbeat(event)

            if event.trigger_type == TriggerType.DAILY_SUGGESTION:
                self._daily_suggestion_count += 1

            # Publish structured results
            if result:
                await publish_heartbeat_results(
                    source=source,
                    summary=result.get("summary", "Heartbeat complete"),
                    details=result.get("details"),
                    suggestions=result.get("suggestions"),
                )
            else:
                await publish_heartbeat_message(
                    content=f"Heartbeat [{event.trigger_type.value}] completed — nothing to report.",
                    source=source,
                )

        except ImportError:
            # Runner not built yet — publish placeholder
            logger.info(f"Heartbeat runner not available yet for {event.trigger_type.value}")
            await publish_heartbeat_message(
                content=f"[{event.trigger_type.value}] Heartbeat tick — runner pending.",
                source=source,
                metadata={"pending_runner": True},
            )

    def reset_circuit_breaker(self) -> None:
        """Manually reset the circuit breaker."""
        self._circuit_breaker_open = False
        self._consecutive_errors = 0
        logger.info("Circuit breaker reset")

    def get_health(self) -> dict[str, Any]:
        """Return health data for the /api/health endpoint."""
        timer_status = self._timer_trigger.get_status()

        return {
            "is_running": self._is_running,
            "last_heartbeat_run": (
                self._last_heartbeat_run.isoformat() if self._last_heartbeat_run else None
            ),
            "next_scheduled_run": timer_status.get("next_scheduled_run"),
            "daily_suggestion_count": self._daily_suggestion_count,
            "circuit_breaker_status": "open" if self._circuit_breaker_open else "closed",
            "consecutive_errors": self._consecutive_errors,
            "daily_api_spend": self._daily_api_spend,
            "trigger": timer_status,
        }


# Global singleton — created during lifespan, accessed by health checks
_scheduler: HeartbeatScheduler | None = None


def get_heartbeat_scheduler() -> HeartbeatScheduler | None:
    """Get the global heartbeat scheduler instance."""
    return _scheduler


def set_heartbeat_scheduler(scheduler: HeartbeatScheduler | None) -> None:
    """Set the global heartbeat scheduler instance."""
    global _scheduler
    _scheduler = scheduler
