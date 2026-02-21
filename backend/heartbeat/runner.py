"""
Woden v2 — Heartbeat Runner

Executes a single heartbeat cycle: loads context, calls the agent core,
streams results over WebSocket, and tracks usage.

Features:
- Exponential backoff on Claude API failure (1m, 2m, 5m, 15m max)
- Circuit breaker: 5 consecutive failures → pause 1 hour
- Position age enrichment (days_held from DB)
- API spend tracking
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.ai.agent import AgentEvent, AgentResult, run_agent
from backend.ai.tools import get_available_tools, get_tools_for_schedule
from backend.ai.tools.messaging import execute_send_telegram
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


def _format_tool_activity(tool_name: str, tool_input: dict) -> str:
    """Build a compact one-liner for a tool call."""
    arg = ""
    for key in ("ticker", "symbol", "query", "file_path", "symbols"):
        val = tool_input.get(key)
        if val:
            if isinstance(val, list):
                val = ", ".join(val[:3])
            arg = f" {str(val)[:40]}"
            break
    return f"⚙️ `{tool_name}`{arg}"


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

    def reset_circuit_breaker(self) -> None:
        """Reset the circuit breaker state."""
        self._consecutive_failures = 0
        self._circuit_open_until = None
        logger.info("Circuit breaker reset")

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
                    from backend.broker.accounts import AccountOperations
                    from backend.ai.tools.broker import _account_id_key
                    if _account_id_key:
                        ops = AccountOperations(app_state.broker_client)
                        portfolio = await ops.get_portfolio(_account_id_key)
                        data["positions"] = [
                            {
                                "symbol": p.symbol,
                                "quantity": float(p.quantity),
                                "current_price": float(p.current_price),
                                "avg_cost": float(p.average_cost),
                                "unrealized_pnl": float(p.pnl),
                                "pnl_percent": float(p.pnl_percent),
                                "market_value": float(p.market_value),
                                "day_pnl": float(p.day_pnl),
                            }
                            for p in portfolio.positions
                        ]
                except Exception as e:
                    logger.debug(f"Could not load positions: {e}")

                # Enrich positions with days_held from DB
                if "positions" in data and data["positions"]:
                    try:
                        from backend.db.connection import get_db
                        from backend.db.repositories.position_repo import PositionRepository
                        async with get_db() as session:
                            repo = PositionRepository(session)
                            db_positions = await repo.get_open()
                            ages = {}
                            now = datetime.now(timezone.utc)
                            for p in db_positions:
                                if p.opened_at:
                                    opened = p.opened_at if p.opened_at.tzinfo else p.opened_at.replace(tzinfo=timezone.utc)
                                    ages[p.symbol] = (now - opened).days
                            for pos in data["positions"]:
                                sym = pos.get("symbol")
                                if sym and sym in ages:
                                    pos["days_held"] = ages[sym]
                    except Exception as e:
                        logger.debug(f"Could not enrich position ages: {e}")

                # Recent realized P&L (last 7 days) for tone calibration
                try:
                    from backend.db.connection import get_db
                    from backend.db.models.position import PositionModel
                    from sqlalchemy import select, func
                    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=7)
                    async with get_db() as session:
                        stmt = select(func.sum(PositionModel.realized_pnl)).where(
                            PositionModel.status == "closed",
                            PositionModel.closed_at >= cutoff,
                        )
                        result = await session.execute(stmt)
                        total = result.scalar()
                        if total is not None:
                            data["recent_pnl"] = float(total)
                except Exception as e:
                    logger.debug(f"Could not load recent P&L: {e}")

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
            sym = pos["symbol"] if isinstance(pos, dict) else pos.symbol
            price = pos["current_price"] if isinstance(pos, dict) else pos.current_price
            current_snapshot[sym] = float(price)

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

        # Check broker connection once for all downstream use
        try:
            from backend.ai.tools.broker import is_broker_connected
            broker_ok = await is_broker_connected()
        except ImportError:
            broker_ok = False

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
            recent_pnl=broker_data.get("recent_pnl"),
            broker_connected=broker_ok,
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

            # Tool activity notification to Telegram
            if event.type == "tool_start" and event.tool_name:
                tool_name = event.tool_name
                if tool_name != "send_telegram_message":
                    tool_input = event.data.get("input", {})
                    msg = _format_tool_activity(tool_name, tool_input)
                    asyncio.create_task(execute_send_telegram({"message": msg}))

        # Attempt with backoff
        result = await self._run_with_backoff(
            schedule_type=schedule_type,
            user_message=user_message,
            context=context,
            on_event=on_event,
            broker_ok=broker_ok,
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

        # Log suggestion count (no enforcement — no-trade days are valid)
        if schedule_type == "morning_scan":
            if suggestions_found > 0:
                logger.info(f"Morning scan: {suggestions_found} suggestion(s)")
            else:
                logger.info("Morning scan: no-trade day")

        # Write cycle summary for cross-cycle continuity
        self._write_cycle_summary(schedule_type, result)
        self._append_heartbeat_log(schedule_type, result)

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

    def _write_cycle_summary(self, schedule_type: str, result: AgentResult) -> None:
        """Write a machine-generated summary of this cycle for the next one."""
        from backend.heartbeat.memory_loader import MEMORY_DIR, ensure_memory_directory
        ensure_memory_directory()

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        # Extract trade proposals and memory writes from events
        proposals: list[str] = []
        memory_writes: list[str] = []
        for event in result.events:
            if event.tool_name == "place_order" and event.type == "tool_start":
                inp = event.data.get("input", {})
                ticker = inp.get("ticker", "?")
                action = inp.get("action", "?")
                qty = inp.get("quantity", "?")
                proposals.append(f"  - {action} {qty} {ticker}")
            if event.tool_name in ("write_memory", "append_memory") and event.type == "tool_start":
                inp = event.data.get("input", {})
                file_path = inp.get("file_path", "?")
                memory_writes.append(file_path)

        lines = [
            "# Last Cycle Summary",
            f"- **Type:** {schedule_type}",
            f"- **Time:** {now}",
            f"- **Tools used:** {', '.join(result.tools_called[:15])}",
        ]

        if proposals:
            lines.append("- **Trade proposals:**")
            lines.extend(proposals)

        # Skip overwrite if Woden already wrote last_cycle.md himself
        if "last_cycle.md" in memory_writes:
            logger.debug("Skipping _write_cycle_summary: Woden already wrote last_cycle.md")
            return

        if memory_writes:
            lines.append(f"- **Memory updated:** {', '.join(sorted(set(memory_writes)))}")

        # Response preview (cap at 600 chars)
        preview = (result.response or "")[:600]
        if preview:
            lines.append(f"\n**Summary:**\n{preview}")

        path = MEMORY_DIR / "last_cycle.md"
        try:
            path.write_text("\n".join(lines), encoding="utf-8")
        except OSError:
            logger.warning("Failed to write last_cycle.md")

    def _append_heartbeat_log(self, schedule_type: str, result: AgentResult) -> None:
        """Append one line to heartbeat_log.md for every cycle that fires."""
        from backend.heartbeat.memory_loader import MEMORY_DIR, ensure_memory_directory
        from zoneinfo import ZoneInfo
        ensure_memory_directory()

        ET = ZoneInfo("America/New_York")
        now_et = datetime.now(ET).strftime("%Y-%m-%d %H:%M ET")
        tools_count = len(set(result.tools_called))
        preview = (result.response or "no output")[:80].replace("\n", " ")

        line = f"- {now_et} | {schedule_type} | fired | {tools_count} tools | {preview}\n"

        path = MEMORY_DIR / "heartbeat_log.md"
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
            # Cap at 500 lines — trim oldest when exceeded
            text = path.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            if len(lines) > 500:
                path.write_text("".join(lines[-500:]), encoding="utf-8")
        except OSError:
            logger.warning("Failed to append to heartbeat_log.md")

    async def _run_with_backoff(
        self,
        schedule_type: str,
        user_message: str,
        context: dict,
        on_event,
        broker_ok: bool = False,
    ) -> AgentResult | None:
        """Run the agent with exponential backoff on failure."""
        last_error = None

        # Only include broker tools when broker is authenticated
        tools, tool_executors = get_tools_for_schedule(schedule_type, broker_connected=broker_ok)

        # Get approval gate so heartbeat trades go through supervised confirmation
        from backend.main import app_state
        approval_gate = getattr(app_state, "approval_gate", None)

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
                    approval_gate=approval_gate,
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

    @staticmethod
    def _count_suggestions(result: AgentResult) -> int:
        """
        Count trade suggestions in the agent result.

        Looks for place_order tool calls — each one is a suggestion.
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

