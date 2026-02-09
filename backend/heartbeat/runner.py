"""
Woden v2 — Heartbeat Runner

Executes a single heartbeat cycle: loads context, calls the agent core,
streams results over WebSocket, and tracks usage.

Features:
- Exponential backoff on Claude API failure (1m, 2m, 5m, 15m max)
- Circuit breaker: 5 consecutive failures → pause 1 hour
- Daily trade suggestion enforcement (morning scan)
- API spend tracking
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from backend.ai.agent import AgentEvent, AgentResult, run_agent
from backend.ai.tools import get_available_tools, get_tools_for_schedule
from backend.heartbeat.contexts import build_heartbeat_context, get_heartbeat_prompt
from backend.heartbeat.daily_tracker import DailyTracker

logger = logging.getLogger(__name__)

# Backoff intervals in seconds
BACKOFF_INTERVALS = [60, 120, 300, 900]  # 1m, 2m, 5m, 15m

# Circuit breaker
CIRCUIT_BREAKER_THRESHOLD = 5
CIRCUIT_BREAKER_COOLDOWN = 3600  # 1 hour

# Extended thinking budget by schedule type (0 = disabled)
THINKING_BUDGET: dict[str, int] = {
    "morning_scan": 6000,
    "eod_review": 3000,
    "weekend_research": 8000,
    # position_check and watchlist_scan: speed matters, no thinking
}

# Price change threshold for position guard (skip Claude if all prices within this %)
POSITION_CHANGE_THRESHOLD = 0.02  # 2%


class HeartbeatRunner:
    """
    Runs individual heartbeat cycles with retry logic and circuit breaker.
    """

    def __init__(self, daily_tracker: DailyTracker | None = None):
        self._tracker = daily_tracker or DailyTracker()
        self._consecutive_failures = 0
        self._circuit_open_until: float | None = None
        # Position guard: symbol → current_price snapshot for change detection
        self._last_position_snapshot: dict[str, float] | None = None

    # ------------------------------------------------------------------
    # Circuit breaker
    # ------------------------------------------------------------------

    def _is_circuit_open(self) -> bool:
        """Check if the circuit breaker is tripped."""
        if self._circuit_open_until is None:
            return False
        if time.time() >= self._circuit_open_until:
            # Cooldown expired, close the circuit
            logger.info("Circuit breaker cooldown expired, resuming heartbeat")
            self._circuit_open_until = None
            self._consecutive_failures = 0
            return False
        return True

    def _trip_circuit_breaker(self) -> None:
        """Trip the circuit breaker after too many consecutive failures."""
        self._circuit_open_until = time.time() + CIRCUIT_BREAKER_COOLDOWN
        remaining_min = CIRCUIT_BREAKER_COOLDOWN // 60
        logger.error(
            f"Circuit breaker TRIPPED: {self._consecutive_failures} consecutive failures. "
            f"Pausing heartbeat for {remaining_min} minutes."
        )

    # ------------------------------------------------------------------
    # WebSocket helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_ws_manager():
        """Get the WebSocket manager (lazy import to avoid circular deps)."""
        try:
            from backend.main import app_state
            return app_state.websocket_manager
        except ImportError:
            return None

    async def _broadcast(self, event_type: str, payload: dict) -> None:
        """Broadcast an event over WebSocket."""
        ws = self._get_ws_manager()
        if ws:
            await ws.broadcast_event(event_type, payload)

    # ------------------------------------------------------------------
    # Broker data helpers
    # ------------------------------------------------------------------

    @staticmethod
    async def _load_broker_data() -> dict[str, Any]:
        """Load positions, account, and market state from the broker."""
        data: dict[str, Any] = {}
        try:
            from backend.main import app_state

            if app_state.broker_client:
                try:
                    data["account"] = await app_state.broker_client.get_account_balance()
                except Exception as e:
                    logger.debug(f"Could not load account data: {e}")

                try:
                    data["positions"] = await app_state.broker_client.get_positions()
                except Exception as e:
                    logger.debug(f"Could not load positions: {e}")

            # Market status — use calendar directly (quote_provider has no get_market_status)
            try:
                from backend.market.calendar import get_market_calendar
                calendar = get_market_calendar()
                market_status = calendar.get_market_status()
                data["market_state"] = {
                    "is_open": market_status.is_open,
                    "session": market_status.session.value,
                    "next_open": market_status.next_open,
                    "next_close": market_status.next_close,
                    "is_holiday": market_status.is_holiday,
                    "holiday_name": market_status.holiday_name,
                }
            except Exception as e:
                logger.debug(f"Could not load market state: {e}")
        except ImportError:
            pass

        return data

    # ------------------------------------------------------------------
    # Position guard
    # ------------------------------------------------------------------

    def _should_skip_position_check(self, broker_data: dict[str, Any]) -> tuple[bool, str]:
        """
        Decide whether to skip a position_check Claude call.

        Returns (should_skip, reason).
        Skips when:
        - No open positions
        - Positions exist but haven't changed meaningfully since last check
        Always runs on first check or when positions are added/removed.
        """
        positions = broker_data.get("positions")

        # No positions at all → skip
        if not positions:
            self._last_position_snapshot = {}
            return True, "No open positions"

        # Build current snapshot: symbol → current_price
        current_snapshot: dict[str, float] = {}
        for pos in positions:
            current_snapshot[pos.symbol] = float(pos.current_price)

        # First check ever → always run
        if self._last_position_snapshot is None:
            self._last_position_snapshot = current_snapshot
            return False, ""

        # Positions added or removed → always run
        if set(current_snapshot.keys()) != set(self._last_position_snapshot.keys()):
            self._last_position_snapshot = current_snapshot
            return False, ""

        # Check if any price moved more than threshold
        for symbol, price in current_snapshot.items():
            last_price = self._last_position_snapshot.get(symbol, 0)
            if last_price == 0:
                self._last_position_snapshot = current_snapshot
                return False, ""
            change = abs(price - last_price) / last_price
            if change >= POSITION_CHANGE_THRESHOLD:
                self._last_position_snapshot = current_snapshot
                return False, ""

        # All prices within threshold → skip
        return True, "Position snapshot unchanged (all prices within 2%)"

    # ------------------------------------------------------------------
    # Core execution
    # ------------------------------------------------------------------

    async def run_cycle(self, schedule_type: str) -> AgentResult | None:
        """
        Execute a single heartbeat cycle.

        Args:
            schedule_type: One of position_check, morning_scan, eod_review,
                          watchlist_scan, weekend_research.

        Returns:
            AgentResult if successful, None if skipped or failed.
        """
        # Check circuit breaker
        if self._is_circuit_open():
            logger.warning("Heartbeat skipped — circuit breaker is open")
            return None

        # Check daily spend limit
        if self._tracker.is_spend_limit_reached():
            logger.warning(
                f"Heartbeat skipped — daily spend limit reached "
                f"(${self._tracker.get_daily_spend():.2f} / "
                f"${self._tracker.get_spend_limit():.2f})"
            )
            await self._broadcast("heartbeat", {
                "event": "spend_limit_reached",
                "daily_spend": self._tracker.get_daily_spend(),
                "limit": self._tracker.get_spend_limit(),
            })
            return None

        # Broadcast heartbeat start
        await self._broadcast("heartbeat", {
            "event": "cycle_start",
            "schedule_type": schedule_type,
        })

        # Load broker data
        broker_data = await self._load_broker_data()

        # Smart Position Guard — skip Claude for position_check when nothing to analyze
        if schedule_type == "position_check":
            should_skip, reason = self._should_skip_position_check(broker_data)
            if should_skip:
                logger.info(f"Position check skipped — {reason}")
                await self._broadcast("heartbeat", {
                    "event": "cycle_skipped",
                    "schedule_type": schedule_type,
                    "reason": reason,
                })
                return None

        # Build context and prompt
        context = await build_heartbeat_context(
            schedule_type=schedule_type,
            positions=broker_data.get("positions"),
            account=broker_data.get("account"),
            market_state=broker_data.get("market_state"),
        )

        user_message = get_heartbeat_prompt(schedule_type)

        # Event callback for streaming
        async def on_event(event: AgentEvent) -> None:
            payload = {
                "heartbeat": True,
                "schedule_type": schedule_type,
                "tool_name": event.tool_name,
                "name": event.tool_name,
                "tool_call_id": event.tool_call_id,
                **event.data,
            }
            await self._broadcast(event.type, payload)

        # Attempt with backoff
        result = await self._run_with_backoff(
            schedule_type=schedule_type,
            user_message=user_message,
            context=context,
            on_event=on_event,
        )

        if result is None:
            return None

        # Track usage
        suggestions_found = self._count_suggestions(result)
        self._tracker.record_cycle(
            schedule_type=schedule_type,
            input_tokens=result.usage.get("input_tokens", 0),
            output_tokens=result.usage.get("output_tokens", 0),
            suggestions_found=suggestions_found,
        )

        # Morning scan enforcement: must produce at least one suggestion
        if schedule_type == "morning_scan" and suggestions_found == 0:
            logger.info("Morning scan produced no suggestions, re-prompting...")
            result = await self._reprompt_for_suggestion(context, on_event)
            if result:
                extra_suggestions = self._count_suggestions(result)
                self._tracker.record_cycle(
                    schedule_type="morning_scan_retry",
                    input_tokens=result.usage.get("input_tokens", 0),
                    output_tokens=result.usage.get("output_tokens", 0),
                    suggestions_found=extra_suggestions,
                )

        # Broadcast completion
        await self._broadcast("heartbeat", {
            "event": "cycle_complete",
            "schedule_type": schedule_type,
            "response_preview": (result.response or "")[:200],
            "tools_called": result.tools_called,
            "usage": result.usage,
        })

        # Stream final response
        if result.response:
            await self._broadcast("response_chunk", {
                "content": result.response,
                "done": True,
                "heartbeat": True,
                "schedule_type": schedule_type,
            })

        return result

    async def _run_with_backoff(
        self,
        schedule_type: str,
        user_message: str,
        context: dict,
        on_event,
    ) -> AgentResult | None:
        """Run the agent with exponential backoff on failure."""
        last_error = None

        # Only include broker tools when broker is authenticated
        from backend.ai.tools.broker import _etrade_client
        broker_ok = _etrade_client is not None
        tools, tool_executors = get_tools_for_schedule(schedule_type, broker_connected=broker_ok)

        # Extended thinking for deep analysis schedules
        budget = THINKING_BUDGET.get(schedule_type, 0)
        thinking_kwargs = (
            {"enable_thinking": True, "thinking_budget": budget}
            if budget > 0
            else {}
        )

        for attempt, delay in enumerate(BACKOFF_INTERVALS):
            try:
                result = await run_agent(
                    user_message=user_message,
                    conversation_history=[],
                    context=context,
                    tools=tools,
                    tool_executors=tool_executors,
                    on_event=on_event,
                    **thinking_kwargs,
                )

                # Success — reset failure counter
                self._consecutive_failures = 0
                return result

            except Exception as e:
                last_error = e
                self._consecutive_failures += 1
                logger.error(
                    f"Heartbeat {schedule_type} attempt {attempt + 1} failed: {e}. "
                    f"Consecutive failures: {self._consecutive_failures}"
                )

                # Check circuit breaker threshold
                if self._consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                    self._trip_circuit_breaker()
                    await self._broadcast("heartbeat", {
                        "event": "circuit_breaker_tripped",
                        "consecutive_failures": self._consecutive_failures,
                        "cooldown_seconds": CIRCUIT_BREAKER_COOLDOWN,
                    })
                    return None

                # Wait before retry (unless it's the last attempt)
                if attempt < len(BACKOFF_INTERVALS) - 1:
                    logger.info(f"Retrying in {delay}s...")
                    await asyncio.sleep(delay)

        # All retries exhausted
        logger.error(f"Heartbeat {schedule_type} failed after all retries: {last_error}")
        await self._broadcast("error", {
            "message": f"Heartbeat {schedule_type} failed: {last_error}",
            "heartbeat": True,
        })
        return None

    async def _reprompt_for_suggestion(
        self,
        context: dict,
        on_event,
    ) -> AgentResult | None:
        """Re-prompt after a morning scan with no suggestions."""
        reprompt = (
            "[Heartbeat: morning_scan_retry]\n\n"
            "Your morning scan did not include a trade suggestion. "
            "You must propose at least ONE trade idea per day. "
            "Look harder — check pre-market movers, recent earnings, "
            "technical breakouts, sector momentum. "
            "Propose a trade with full rationale, entry, stop, and target."
        )

        # Only include broker tools when broker is authenticated
        from backend.ai.tools.broker import _etrade_client
        broker_ok = _etrade_client is not None
        tools, tool_executors = get_available_tools(broker_connected=broker_ok)

        try:
            result = await run_agent(
                user_message=reprompt,
                conversation_history=[],
                context=context,
                tools=tools,
                tool_executors=tool_executors,
                on_event=on_event,
            )
            return result
        except Exception as e:
            logger.error(f"Morning scan retry also failed: {e}")
            return None

    @staticmethod
    def _count_suggestions(result: AgentResult) -> int:
        """
        Count trade suggestions in the agent result.

        Looks for propose_trade tool calls — each one is a suggestion.
        """
        return sum(1 for t in result.tools_called if t == "place_order")

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Get current runner status."""
        return {
            "consecutive_failures": self._consecutive_failures,
            "circuit_breaker_open": self._is_circuit_open(),
            "circuit_open_until": (
                datetime.fromtimestamp(self._circuit_open_until, tz=timezone.utc).isoformat()
                if self._circuit_open_until
                else None
            ),
            "daily_usage": self._tracker.get_today_summary(),
        }


# ---------------------------------------------------------------------------
# Module-level bridge for the trigger-based scheduler
# ---------------------------------------------------------------------------

# Shared runner instance (created on first call)
_runner: HeartbeatRunner | None = None


def _get_runner() -> HeartbeatRunner:
    global _runner
    if _runner is None:
        _runner = HeartbeatRunner()
    return _runner


async def run_heartbeat(event) -> dict[str, Any] | None:
    """
    Module-level entry point called by the trigger-based scheduler.

    Bridges the TriggerEvent-based scheduler to the HeartbeatRunner.
    Maps TriggerType to schedule_type strings used by HeartbeatRunner.

    Args:
        event: TriggerEvent from the trigger system.

    Returns:
        Dict with summary, details, and suggestions, or None.
    """
    from backend.heartbeat.trigger import TriggerType

    # Map TriggerType enum to schedule_type strings
    type_map = {
        TriggerType.MORNING_SCAN: "morning_scan",
        TriggerType.POSITION_CHECK: "position_check",
        TriggerType.EOD_REVIEW: "eod_review",
        TriggerType.RESEARCH: "weekend_research",
        TriggerType.DAILY_SUGGESTION: "morning_scan",
        TriggerType.MANUAL: "watchlist_scan",
    }

    schedule_type = type_map.get(event.trigger_type, "watchlist_scan")
    runner = _get_runner()

    result = await runner.run_cycle(schedule_type)

    if result is None:
        return None

    # Build structured result for the feed publisher
    suggestions_count = runner._count_suggestions(result)
    return {
        "summary": (result.response or "")[:200],
        "details": {
            "tools_called": result.tools_called,
            "usage": result.usage,
            "schedule_type": schedule_type,
        },
        "suggestions": (
            [{"symbol": "trade", "action": "proposed", "reason": "via heartbeat"}]
            if suggestions_count > 0
            else None
        ),
    }
