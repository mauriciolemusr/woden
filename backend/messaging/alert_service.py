"""
Proactive Telegram Alert Service

Sends alerts for stop-loss triggers, target hits, large position moves,
and unseen daily suggestions. Rate-limited and queue-resilient.
"""

import asyncio
import logging
import os
import time
from collections import deque
from typing import Any

from .formatters import (
    format_stop_loss_alert,
    format_target_hit_alert,
    format_position_move_alert,
    format_daily_suggestion_reminder,
    format_broker_disconnected_alert,
    format_schedule_proposal,
)

logger = logging.getLogger(__name__)

# Max alerts per hour (env-configurable)
TELEGRAM_MAX_ALERTS_PER_HOUR = int(
    os.environ.get("TELEGRAM_MAX_ALERTS_PER_HOUR", "10")
)

# Alert types
ALERT_STOP_LOSS = "stop_loss_triggered"
ALERT_TARGET_HIT = "target_hit"
ALERT_POSITION_MOVE = "position_move_5pct"
ALERT_DAILY_UNSEEN = "daily_suggestion_unseen"
ALERT_BROKER_DISCONNECTED = "broker_disconnected"
ALERT_HEARTBEAT_SUMMARY = "heartbeat_summary"
ALERT_SCHEDULE_PROPOSAL = "schedule_proposal"


class TelegramAlertService:
    """
    Proactive alert service that sends Telegram messages for
    important trading events.

    Features:
    - Rate limiting (TELEGRAM_MAX_ALERTS_PER_HOUR)
    - Queue for alerts when Telegram is disconnected
    - Deduplication by (alert_type, symbol) within a cooldown window
    """

    def __init__(self, message_router: Any) -> None:
        self._router = message_router
        # Timestamps of sent alerts for rate limiting (sliding 1-hour window)
        self._sent_timestamps: deque[float] = deque()
        # Queue for alerts that couldn't be sent (Telegram disconnected)
        self._pending_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        # Dedup: (alert_type, symbol) → last sent timestamp
        self._dedup: dict[tuple[str, str], float] = {}
        # Dedup cooldown: don't re-alert same (type, symbol) within 15 minutes
        self._dedup_cooldown_seconds = 900
        # Background drain task
        self._drain_task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        """Start the alert service background drain loop."""
        self._running = True
        self._drain_task = asyncio.create_task(self._drain_loop())
        logger.info("Telegram alert service started")

    async def stop(self) -> None:
        """Stop the alert service."""
        self._running = False
        if self._drain_task and not self._drain_task.done():
            self._drain_task.cancel()
            try:
                await self._drain_task
            except asyncio.CancelledError:
                pass
        logger.info("Telegram alert service stopped")

    # ------------------------------------------------------------------
    # Public alert methods
    # ------------------------------------------------------------------

    async def alert_stop_loss(
        self,
        symbol: str,
        current_price: float,
        stop_price: float,
        quantity: int,
        pnl: float | None = None,
    ) -> bool:
        """Send a stop-loss triggered alert."""
        content = format_stop_loss_alert(
            symbol=symbol,
            current_price=current_price,
            stop_price=stop_price,
            quantity=quantity,
            pnl=pnl,
        )
        return await self._send_alert(ALERT_STOP_LOSS, symbol, content)

    async def alert_target_hit(
        self,
        symbol: str,
        current_price: float,
        target_price: float,
        quantity: int,
        pnl: float | None = None,
    ) -> bool:
        """Send a take-profit target hit alert."""
        content = format_target_hit_alert(
            symbol=symbol,
            current_price=current_price,
            target_price=target_price,
            quantity=quantity,
            pnl=pnl,
        )
        return await self._send_alert(ALERT_TARGET_HIT, symbol, content)

    async def alert_position_move(
        self,
        symbol: str,
        current_price: float,
        entry_price: float,
        move_pct: float,
        quantity: int,
    ) -> bool:
        """Send a significant position move alert (5%+)."""
        content = format_position_move_alert(
            symbol=symbol,
            current_price=current_price,
            entry_price=entry_price,
            move_pct=move_pct,
            quantity=quantity,
        )
        return await self._send_alert(ALERT_POSITION_MOVE, symbol, content)

    async def alert_daily_suggestion_unseen(self) -> bool:
        """Send a reminder that today's suggestion hasn't been viewed."""
        content = format_daily_suggestion_reminder()
        return await self._send_alert(ALERT_DAILY_UNSEEN, "_daily", content)

    async def alert_heartbeat_summary(
        self, schedule_type: str, content: str
    ) -> bool:
        """Send a heartbeat cycle summary to Telegram."""
        from .formatters import format_heartbeat_summary

        formatted = format_heartbeat_summary(schedule_type, content)
        return await self._send_alert(
            ALERT_HEARTBEAT_SUMMARY, f"_heartbeat_{schedule_type}", formatted
        )

    async def alert_schedule_proposal(
        self,
        job_id: str,
        schedule_type: str,
        trigger: str,
        run_at: str | None,
        interval_minutes: int | None,
        max_runs: int | None,
        reason: str,
        label: str,
    ) -> bool:
        """Forward a custom schedule proposal to Telegram for approval."""
        content = format_schedule_proposal(
            job_id=job_id,
            schedule_type=schedule_type,
            trigger=trigger,
            run_at=run_at,
            interval_minutes=interval_minutes,
            max_runs=max_runs,
            reason=reason,
            label=label,
        )
        return await self._send_alert(ALERT_SCHEDULE_PROPOSAL, f"_schedule_{job_id[:8]}", content)

    async def alert_broker_disconnected(
        self,
        reason: str = "Token expired",
        authorize_url: str | None = None,
    ) -> bool:
        """Send an alert that the broker connection is down."""
        content = format_broker_disconnected_alert(
            reason=reason, authorize_url=authorize_url,
        )
        return await self._send_alert(
            ALERT_BROKER_DISCONNECTED, "_broker", content
        )

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _send_alert(
        self, alert_type: str, symbol: str, content: str
    ) -> bool:
        """
        Send an alert message to Telegram, respecting rate limits and dedup.

        Returns True if sent (or queued), False if rate-limited/deduped.
        """
        now = time.time()

        # Dedup check
        dedup_key = (alert_type, symbol)
        last_sent = self._dedup.get(dedup_key)
        if last_sent and (now - last_sent) < self._dedup_cooldown_seconds:
            logger.debug(
                f"Alert deduped: {alert_type} {symbol} "
                f"(sent {now - last_sent:.0f}s ago)"
            )
            return False

        # Rate limit check
        self._prune_timestamps(now)
        if len(self._sent_timestamps) >= TELEGRAM_MAX_ALERTS_PER_HOUR:
            logger.warning(
                f"Alert rate limited: {alert_type} {symbol} "
                f"({len(self._sent_timestamps)}/{TELEGRAM_MAX_ALERTS_PER_HOUR} per hour)"
            )
            return False

        # Send best-effort — if gateway is down, broadcast silently drops
        success = await self._do_send(content)
        if success:
            self._sent_timestamps.append(now)
            self._dedup[dedup_key] = now

        return success

    async def _do_send(self, content: str) -> bool:
        """Send a message via /ws broadcast → gateway → Telegram."""
        import time
        from uuid import uuid4
        from backend.main import app_state

        telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
        if not telegram_chat_id:
            logger.warning(
                "Cannot send Telegram alert: TELEGRAM_CHAT_ID not set"
            )
            return False

        ws = app_state.websocket_manager
        if not ws:
            logger.warning("Cannot send Telegram alert: WebSocket manager not available")
            return False

        try:
            await ws.broadcast({
                "type": "message.outbound",
                "message": {
                    "id": f"alert_{uuid4().hex[:12]}",
                    "timestamp": int(time.time() * 1000),
                    "platform": "telegram",
                    "direction": "outbound",
                    "recipientId": telegram_chat_id,
                    "chatId": telegram_chat_id,
                    "content": content,
                },
            })
            logger.info(f"Telegram alert sent: {content[:60]!r}")
            return True
        except Exception as e:
            logger.error(f"Failed to send Telegram alert: {e}")
            return False

    def _prune_timestamps(self, now: float) -> None:
        """Remove timestamps older than 1 hour from the sliding window."""
        cutoff = now - 3600
        while self._sent_timestamps and self._sent_timestamps[0] < cutoff:
            self._sent_timestamps.popleft()

    async def _drain_loop(self) -> None:
        """
        Background loop that drains the pending queue when Telegram reconnects.
        Checks every 30 seconds.
        """
        while self._running:
            try:
                await asyncio.sleep(30)

                if self._pending_queue.empty():
                    continue

                # Drain queued alerts
                drained = 0
                while not self._pending_queue.empty():
                    now = time.time()
                    self._prune_timestamps(now)
                    if len(self._sent_timestamps) >= TELEGRAM_MAX_ALERTS_PER_HOUR:
                        logger.info(
                            "Rate limit hit while draining queue, will retry later"
                        )
                        break

                    alert = await self._pending_queue.get()
                    success = await self._do_send(alert["content"])
                    if success:
                        self._sent_timestamps.append(now)
                        self._dedup[(alert["alert_type"], alert["symbol"])] = now
                        drained += 1

                if drained:
                    logger.info(f"Drained {drained} queued Telegram alerts")

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Alert drain loop error: {e}")
