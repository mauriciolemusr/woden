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
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.ai.agent import AgentEvent, AgentResult, run_agent
from backend.ai.client import ClaudeOverloadedError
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
API_OVERLOAD_COOLDOWN = 1800  # 30 minutes — pause all heartbeats on 529

# Extended thinking budget by schedule type (0 = disabled)
THINKING_BUDGET: dict[str, int] = {
    "morning_scan": 6000,
    "eod_review": 3000,
    "weekend_research": 8000,
    # position_check and watchlist_scan: speed matters, no thinking
}

# Price change threshold for position guard
POSITION_CHANGE_THRESHOLD = 0.015  # 1.5%

# Smarter position guard constants
HOURLY_MINIMUM_SECONDS = 3600  # At least one Claude call per hour
POSITION_AGE_REVIEW_DAYS = 14  # Thesis review after 14 days
MARKET_EDGE_MINUTES = 30  # First/last 30 min of session

# Intel thread constants
INTEL_THREAD_MAX_ENTRIES = 40
MEMORY_DIR = Path(__file__).parent.parent.parent / "data" / "woden_memory"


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
        self._api_overloaded_until: float | None = None
        # Position guard: symbol → current_price snapshot for change detection
        self._last_position_snapshot: dict[str, float] | None = None
        # Telegram skip throttle: only alert on anomalous skips, max 1/hour
        self._last_skip_telegram: datetime | None = None
        # Smarter position guard: track last Claude call time
        self._last_claude_call: float | None = None
        # Last known VIX level for position guard
        self._last_vix: float | None = None
        # Current VIX for adaptive scheduling
        self.current_vix: float | None = None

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

    def _is_api_overloaded(self) -> bool:
        """Check if we're in API overload cooldown (529 pause)."""
        if self._api_overloaded_until is None:
            return False
        if time.time() >= self._api_overloaded_until:
            self._api_overloaded_until = None
            logger.info("API overload cooldown expired, resuming heartbeat")
            asyncio.create_task(execute_send_telegram(
                {"message": "✅ Anthropic API restored — heartbeat resuming."}
            ))
            return False
        return True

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
        Multi-signal position guard. Only skip when ALL signals are quiet.

        Returns (should_skip, reason).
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
            return False, "First position check"

        # Positions added or removed → always run
        if set(current_snapshot.keys()) != set(self._last_position_snapshot.keys()):
            self._last_position_snapshot = current_snapshot
            return False, "Position set changed"

        # Signal 1: Price change > 1.5% on any position
        for symbol, price in current_snapshot.items():
            last_price = self._last_position_snapshot.get(symbol, 0)
            if last_price == 0:
                self._last_position_snapshot = current_snapshot
                return False, f"New price data for {symbol}"
            change = abs(price - last_price) / last_price
            if change >= POSITION_CHANGE_THRESHOLD:
                self._last_position_snapshot = current_snapshot
                return False, f"{symbol} moved {change:.1%}"

        # Signal 2: VIX change > 1.0 pt since last check
        try:
            vix = self._fetch_vix_quick()
            if vix is not None:
                self.current_vix = vix  # Expose for adaptive scheduling
                if self._last_vix is not None:
                    delta = abs(vix - self._last_vix)
                    if delta > 1.0:
                        self._last_vix = vix
                        self._last_position_snapshot = current_snapshot
                        return False, f"VIX moved {delta:.1f}pt"
                self._last_vix = vix
        except Exception:
            pass

        # Signal 3: Intel thread contains urgent items
        try:
            intel_path = MEMORY_DIR / "intel_thread.md"
            if intel_path.exists():
                intel_text = intel_path.read_text(encoding="utf-8").lower()
                urgent_keywords = ["stop_hit", "stop_triggered", "urgent", "alert_fired", "triggered", "breaking"]
                if any(kw in intel_text for kw in urgent_keywords):
                    self._last_position_snapshot = current_snapshot
                    return False, "Intel thread contains urgent items"
        except Exception:
            pass

        # Signal 4: Time since last Claude call > adaptive minimum (VIX-based)
        vix = self.current_vix or 18
        if vix < 18:
            hourly_min = 10800    # 3h calm
        elif vix < 25:
            hourly_min = 7200     # 2h normal
        elif vix < 30:
            hourly_min = 3600     # 1h elevated
        else:
            hourly_min = 1800     # 30m crisis

        now = time.time()
        if self._last_claude_call is not None:
            elapsed = now - self._last_claude_call
            if elapsed > hourly_min:
                self._last_position_snapshot = current_snapshot
                return False, f"Hourly minimum ({elapsed / 60:.0f}min since last)"
        else:
            # No previous call → always run
            self._last_position_snapshot = current_snapshot
            return False, "No previous Claude call recorded"

        # Signal 5: Position age > 14 days (thesis review needed)
        for pos in positions:
            days_held = pos.get("days_held") if isinstance(pos, dict) else getattr(pos, "days_held", None)
            if days_held is not None and days_held > POSITION_AGE_REVIEW_DAYS:
                self._last_position_snapshot = current_snapshot
                sym = pos["symbol"] if isinstance(pos, dict) else pos.symbol
                return False, f"{sym} held {days_held}d — thesis review"

        # Signal 6: First/last 30 min of market session
        try:
            from zoneinfo import ZoneInfo
            CT = ZoneInfo("America/Chicago")
            now_ct = datetime.now(CT)
            market_open = now_ct.replace(hour=9, minute=30, second=0, microsecond=0)
            market_close = now_ct.replace(hour=16, minute=0, second=0, microsecond=0)
            minutes_since_open = (now_ct - market_open).total_seconds() / 60
            minutes_to_close = (market_close - now_ct).total_seconds() / 60
            if 0 <= minutes_since_open <= MARKET_EDGE_MINUTES:
                self._last_position_snapshot = current_snapshot
                return False, "First 30min of session"
            if 0 <= minutes_to_close <= MARKET_EDGE_MINUTES:
                self._last_position_snapshot = current_snapshot
                return False, "Last 30min of session"
        except Exception:
            pass

        # All signals quiet → skip
        return True, "All signals quiet (price <1.5%, VIX stable, no urgency)"

    def _fetch_vix_quick(self) -> float | None:
        """Quick synchronous VIX fetch from FMP cache or API."""
        try:
            # Try cached price file first
            import pandas as pd
            vix_cache = Path(__file__).parent.parent.parent / "data" / "cache" / "prices" / "_VIX.parquet"
            if vix_cache.exists():
                df = pd.read_parquet(vix_cache)
                if len(df) > 0:
                    return float(df.iloc[-1].get("close", df.iloc[-1].get("Close", 0)))
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Goal progress computation (Change 2)
    # ------------------------------------------------------------------

    def _compute_goal_progress(self) -> dict[str, Any] | None:
        """
        Compute goal metrics from track_record.md and goals.md.

        Returns structured dict for context injection, or None if no data.
        """
        try:
            track_record_path = MEMORY_DIR / "track_record.md"
            goals_path = MEMORY_DIR / "persona" / "goals.md"

            if not track_record_path.exists():
                return None

            track_text = track_record_path.read_text(encoding="utf-8")

            # Parse realized P&L from track_record.md
            # Look for lines with $ amounts (P&L column)
            realized_total = 0.0
            trade_count = 0
            wins = 0
            losses = 0
            for line in track_text.splitlines():
                # Match P&L entries like "+$150.00" or "-$50.00" or "$150" in table rows
                pnl_matches = re.findall(r'[+-]?\$[\d,]+(?:\.\d{2})?', line)
                for match in pnl_matches:
                    try:
                        val = float(match.replace('$', '').replace(',', ''))
                        realized_total += val
                        trade_count += 1
                        if val > 0:
                            wins += 1
                        elif val < 0:
                            losses += 1
                    except ValueError:
                        continue

            # Read active challenge/goal from goals.md
            target = None
            deadline = None
            challenge_name = None
            if goals_path.exists():
                goals_text = goals_path.read_text(encoding="utf-8")
                # Look for target amount
                target_match = re.search(r'(?:target|goal).*?\$?([\d,]+)', goals_text, re.IGNORECASE)
                if target_match:
                    target = float(target_match.group(1).replace(',', ''))
                # Look for deadline
                deadline_match = re.search(r'(?:deadline|by|before).*?(\d{4}-\d{2}-\d{2})', goals_text, re.IGNORECASE)
                if deadline_match:
                    deadline = deadline_match.group(1)
                # Challenge name
                for line in goals_text.splitlines():
                    if line.strip().startswith('#') and 'challenge' in line.lower():
                        challenge_name = line.strip().lstrip('#').strip()
                        break

            result: dict[str, Any] = {
                "realized_pnl": realized_total,
                "trade_count": trade_count,
                "wins": wins,
                "losses": losses,
                "win_rate": (wins / trade_count * 100) if trade_count > 0 else 0,
            }

            if target is not None:
                result["target"] = target
                result["remaining"] = target - realized_total
                result["progress_pct"] = (realized_total / target * 100) if target > 0 else 0
                if challenge_name:
                    result["challenge"] = challenge_name

            if deadline:
                try:
                    deadline_dt = datetime.strptime(deadline, "%Y-%m-%d")
                    days_left = (deadline_dt - datetime.now()).days
                    result["deadline"] = deadline
                    result["days_left"] = max(0, days_left)
                    if days_left > 0 and target is not None:
                        remaining = target - realized_total
                        result["daily_pace_needed"] = remaining / days_left if remaining > 0 else 0
                except ValueError:
                    pass

            return result

        except Exception as e:
            logger.debug(f"Goal progress computation failed: {e}")
            return None

    # ------------------------------------------------------------------
    # Intel thread extraction (Change 6)
    # ------------------------------------------------------------------

    def _extract_and_append_intel(self, schedule_type: str, result: AgentResult) -> None:
        """
        Extract key signals from Woden's response via regex and append to intel_thread.md.

        Rotating buffer of max INTEL_THREAD_MAX_ENTRIES entries.
        """
        if not result.response:
            return

        try:
            from zoneinfo import ZoneInfo
            CT = ZoneInfo("America/Chicago")
            now_ct = datetime.now(CT).strftime("%H:%M CT")
            response = result.response

            intel_lines: list[str] = []

            # Extract action outputs (TRADE_PROPOSAL, POSITION_ACTION, ALERT, HOLD)
            for tag in ["TRADE_PROPOSAL", "POSITION_ACTION", "ALERT", "HOLD"]:
                pattern = rf'{tag}[:\s]*\{{([^}}]+)\}}'
                matches = re.findall(pattern, response, re.IGNORECASE)
                for m in matches:
                    intel_lines.append(f"[{now_ct}] [{schedule_type}] {tag}: {m[:120]}")

            # Extract tickers with price context
            ticker_prices = re.findall(
                r'\b([A-Z]{1,5})\b.*?\$(\d+(?:\.\d{2})?)', response
            )
            seen_tickers: set[str] = set()
            for ticker, price in ticker_prices[:5]:
                if ticker not in seen_tickers and len(ticker) >= 2:
                    # Skip common words that look like tickers
                    if ticker in {"THE", "AND", "FOR", "ARE", "NOT", "BUT", "ALL", "CAN", "HAS"}:
                        continue
                    seen_tickers.add(ticker)
                    # Find surrounding context (20 chars each side)
                    idx = response.find(f"${price}")
                    if idx >= 0:
                        context_start = max(0, idx - 30)
                        context_end = min(len(response), idx + 30)
                        ctx = response[context_start:context_end].replace('\n', ' ').strip()
                        intel_lines.append(f"[{now_ct}] [{schedule_type}] {ticker} ${price}: {ctx[:80]}")

            # Extract VIX readings
            vix_matches = re.findall(r'VIX[:\s]+(\d+(?:\.\d+)?)', response, re.IGNORECASE)
            for vix_val in vix_matches[:1]:
                intel_lines.append(f"[{now_ct}] [{schedule_type}] VIX: {vix_val}")

            # Extract stop/target proximity flags
            stop_flags = re.findall(
                r'(approaching|near|at|hit|breached|triggered)\s+(stop|target|support|resistance)',
                response, re.IGNORECASE
            )
            for verb, level in stop_flags[:2]:
                intel_lines.append(f"[{now_ct}] [{schedule_type}] {verb} {level}")

            if not intel_lines:
                return

            # Write to intel_thread.md with rotation
            intel_path = MEMORY_DIR / "intel_thread.md"
            existing_lines: list[str] = []
            if intel_path.exists():
                existing_lines = [
                    l for l in intel_path.read_text(encoding="utf-8").splitlines()
                    if l.strip()
                ]

            # Add new lines, keep last N entries
            all_lines = existing_lines + intel_lines
            all_lines = all_lines[-INTEL_THREAD_MAX_ENTRIES:]

            intel_path.write_text("\n".join(all_lines) + "\n", encoding="utf-8")

        except Exception as e:
            logger.debug(f"Intel extraction failed: {e}")

    # ------------------------------------------------------------------
    # Core execution
    # ------------------------------------------------------------------

    async def run_cycle(
        self,
        schedule_type: str,
        bypass_position_guard: bool = False,
        label: str = "",
        custom_task: str | None = None,
    ) -> AgentResult | None:
        """
        Execute a single heartbeat cycle.

        Args:
            schedule_type: One of position_check, morning_scan, eod_review,
                          watchlist_scan, weekend_research.
            bypass_position_guard: When True, skip the position guard entirely
                (used for custom/manual jobs so they always run Claude).
            label: Optional human-readable label for Telegram notifications.

        Returns:
            AgentResult if successful, None if skipped or failed.
        """
        # Check circuit breaker
        if self._is_circuit_open():
            logger.warning("Heartbeat skipped — circuit breaker is open")
            return None

        # Check API overload cooldown
        if self._is_api_overloaded():
            remaining = int((self._api_overloaded_until - time.time()) / 60)
            logger.info(f"API overload cooldown active — skipping {schedule_type} ({remaining}m remaining)")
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
        # Prefer app_state.broker_client (same ref used by _load_broker_data)
        broker_ok = False
        try:
            from backend.main import app_state
            bc = getattr(app_state, "broker_client", None)
            if bc is not None and bc.is_authenticated():
                broker_ok = True
        except Exception:
            pass
        if not broker_ok:
            try:
                from backend.ai.tools.broker import is_broker_connected
                broker_ok = await is_broker_connected()
            except ImportError:
                pass

        # Smart Position Guard — skip Claude for position_check when nothing to analyze
        if schedule_type == "position_check" and not bypass_position_guard:
            should_skip, reason = self._should_skip_position_check(broker_data)
            if should_skip:
                logger.info(f"Position check skipped — {reason}")
                await self._broadcast("heartbeat", {
                    "event": "cycle_skipped",
                    "schedule_type": schedule_type,
                    "reason": reason,
                })
                self._append_heartbeat_log_skip(schedule_type, reason)
                # Only Telegram-notify anomalous skips (not normal "no positions" state)
                _SKIP_NOTIFY_REASONS = {"market_closed", "already_ran", "error"}
                reason_lower = reason.lower()
                if any(r in reason_lower for r in _SKIP_NOTIFY_REASONS):
                    now = datetime.now(timezone.utc)
                    if (self._last_skip_telegram is None or
                            (now - self._last_skip_telegram).total_seconds() > 3600):
                        self._last_skip_telegram = now
                        asyncio.create_task(execute_send_telegram({
                            "message": f"⚠️ Heartbeat skip: `{schedule_type}` — {reason}"
                        }))
                return None
        elif schedule_type == "position_check" and bypass_position_guard:
            # Update snapshot for future scheduled checks, but don't block this run
            self._should_skip_position_check(broker_data)

        # For custom/manual jobs: send Telegram "starting" notification immediately
        if bypass_position_guard:
            label_str = f" ({label})" if label else ""
            asyncio.create_task(
                execute_send_telegram({"message": f"🔔 Heartbeat{label_str}: `{schedule_type}` starting…"})
            )

        # Compute goal progress (Change 2)
        goal_progress = self._compute_goal_progress()

        # Build context and prompt
        context = await build_heartbeat_context(
            schedule_type=schedule_type,
            positions=broker_data.get("positions"),
            account=broker_data.get("account"),
            market_state=broker_data.get("market_state"),
            recent_pnl=broker_data.get("recent_pnl"),
            broker_connected=broker_ok,
            goal_progress=goal_progress,
        )

        user_message = custom_task if custom_task else get_heartbeat_prompt(schedule_type)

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

            # Alert on tool errors (Fix 8)
            if event.type == "tool_end" and event.tool_name:
                result_preview = event.data.get("result_preview", "")
                if '"error"' in result_preview and event.tool_name != "send_telegram_message":
                    asyncio.create_task(execute_send_telegram({
                        "message": f"⚠️ Tool error: `{event.tool_name}` — {result_preview[:200]}"
                    }))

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

        # Track last Claude call time for position guard
        self._last_claude_call = time.time()

        # Extract intel for cross-cycle thread (Change 6)
        self._extract_and_append_intel(schedule_type, result)

        # Track usage
        suggestions_found = self._count_suggestions(result)
        self._tracker.record_cycle(
            schedule_type=schedule_type,
            input_tokens=result.usage.get("input_tokens", 0),
            output_tokens=result.usage.get("output_tokens", 0),
            suggestions_found=suggestions_found,
        )

        # Alert on 0 tools used (anomaly — agent did nothing) (Fix 8)
        if len(result.tools_called) == 0:
            logger.warning(f"Heartbeat {schedule_type} completed with 0 tool calls")
            self._append_heartbeat_log_skip(schedule_type, "completed_zero_tools")
            asyncio.create_task(execute_send_telegram({
                "message": f"⚠️ Heartbeat `{schedule_type}` completed with 0 tool calls — agent may be confused."
            }))

        # Log suggestion count (no enforcement — no-trade days are valid)
        if schedule_type == "morning_scan":
            if suggestions_found > 0:
                logger.info(f"Morning scan: {suggestions_found} suggestion(s)")
            else:
                logger.info("Morning scan: no-trade day")

        # Write cycle summary for cross-cycle continuity
        self._write_cycle_summary(schedule_type, result)
        self._append_heartbeat_log(schedule_type, result)

        # A1: Auto-generate journal_recent.md at EOD
        if schedule_type == "eod_review":
            self._generate_journal_recent()
            self._daily_memory_hygiene()  # A3
            self._generate_raven_intel_summary()  # A5

        # B6: Save snapshot for delta computation
        if schedule_type == "position_check":
            self._save_position_snapshot(broker_data)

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

    def _append_heartbeat_log_skip(self, schedule_type: str, reason: str) -> None:
        """Append a skip line to heartbeat_log.md."""
        from backend.heartbeat.memory_loader import MEMORY_DIR, ensure_memory_directory
        from zoneinfo import ZoneInfo
        ensure_memory_directory()

        CT = ZoneInfo("America/Chicago")
        now_ct = datetime.now(CT).strftime("%Y-%m-%d %H:%M CT")
        line = f"- {now_ct} | {schedule_type} | skipped | {reason}\n"

        path = MEMORY_DIR / "heartbeat_log.md"
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            logger.warning("Failed to append skip to heartbeat_log.md")

    def _append_heartbeat_log(self, schedule_type: str, result: AgentResult) -> None:
        """Append one line to heartbeat_log.md for every cycle that fires."""
        from backend.heartbeat.memory_loader import MEMORY_DIR, ensure_memory_directory
        from zoneinfo import ZoneInfo
        ensure_memory_directory()

        CT = ZoneInfo("America/Chicago")
        now_ct = datetime.now(CT).strftime("%Y-%m-%d %H:%M CT")
        tools_count = len(set(result.tools_called))
        preview = (result.response or "no output")[:80].replace("\n", " ")

        line = f"- {now_ct} | {schedule_type} | fired | {tools_count} tools | {preview}\n"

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
        # API overload guard — skip silently while in 529 cooldown
        if self._is_api_overloaded():
            remaining = int((self._api_overloaded_until - time.time()) / 60)
            logger.info(f"API overload cooldown active — skipping {schedule_type} ({remaining}m remaining)")
            return None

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
                # 529 overload — pause everything for 30 min, no retry spam
                if isinstance(e, ClaudeOverloadedError):
                    self._api_overloaded_until = time.time() + API_OVERLOAD_COOLDOWN
                    logger.error("API overloaded (529) — pausing all heartbeats for 30 minutes")
                    asyncio.create_task(execute_send_telegram(
                        {"message": "⚠️ Anthropic API overloaded — pausing heartbeat for 30 min."}
                    ))
                    return None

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
    # A1: Auto-generate journal_recent.md
    # ------------------------------------------------------------------

    def _generate_journal_recent(self) -> None:
        """Extract last 3 entries from current month journal, write journal_recent.md."""
        try:
            now = datetime.now(timezone.utc)
            journal_path = MEMORY_DIR / "journal" / f"{now.strftime('%Y-%m')}.md"
            if not journal_path.exists():
                return

            content = journal_path.read_text(encoding="utf-8")
            # Split by date headers (## YYYY-MM-DD or ### YYYY-MM-DD)
            entries = re.split(r'(?=^#{2,3}\s+\d{4}-\d{2}-\d{2})', content, flags=re.MULTILINE)
            entries = [e.strip() for e in entries if e.strip() and re.match(r'^#{2,3}\s+\d{4}', e)]

            if not entries:
                return

            recent = entries[-3:]
            output = "# Recent Journal\n_Auto-generated at EOD._\n\n" + "\n\n".join(recent)
            if len(output) > 600:
                output = output[:600] + "\n..."

            recent_path = MEMORY_DIR / "journal_recent.md"
            recent_path.write_text(output, encoding="utf-8")
            logger.info("Generated journal_recent.md from last 3 entries")
        except Exception as e:
            logger.debug(f"journal_recent.md generation failed: {e}")

    # ------------------------------------------------------------------
    # A3: Daily memory hygiene at EOD
    # ------------------------------------------------------------------

    def _daily_memory_hygiene(self) -> None:
        """Post-EOD cleanup: clear session_state, prune stale next_actions."""
        try:
            # Clear session_state.md
            session_path = MEMORY_DIR / "session_state.md"
            if session_path.exists():
                session_path.write_text("", encoding="utf-8")

            # Prune next_actions.md entries older than 48h
            next_path = MEMORY_DIR / "next_actions.md"
            if next_path.exists():
                content = next_path.read_text(encoding="utf-8")
                lines = content.splitlines()
                now = datetime.now(timezone.utc)
                kept: list[str] = []
                pruned = 0
                for line in lines:
                    # Match date patterns like (2026-02-25)
                    m = re.search(r'\((\d{4}-\d{2}-\d{2})\)', line)
                    if m:
                        try:
                            entry_date = datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                            if (now - entry_date).total_seconds() > 172800:  # 48h
                                pruned += 1
                                continue
                        except ValueError:
                            pass
                    kept.append(line)
                if pruned > 0:
                    next_path.write_text("\n".join(kept), encoding="utf-8")
                    logger.info(f"Pruned {pruned} stale items from next_actions.md")

            # Flag stale watchlist.md
            watchlist_path = MEMORY_DIR / "watchlist.md"
            if watchlist_path.exists():
                age = time.time() - watchlist_path.stat().st_mtime
                if age > 86400:  # >24h
                    logger.info("watchlist.md not modified today — will remind in morning context")

            logger.info("Daily memory hygiene complete")
        except Exception as e:
            logger.debug(f"Daily memory hygiene failed: {e}")

    # ------------------------------------------------------------------
    # A5: Auto-generate raven_intel_summary.md
    # ------------------------------------------------------------------

    def _generate_raven_intel_summary(self) -> None:
        """Read _aggregated.json and write formatted raven_intel_summary.md."""
        try:
            import json
            agg_path = Path(__file__).parent.parent.parent / "data" / "ravens" / "_aggregated.json"
            if not agg_path.exists():
                return

            data = json.loads(agg_path.read_text(encoding="utf-8"))
            convergences = data.get("convergences", [])
            all_flags = data.get("all_flags", {})

            lines = ["# Raven Intel Summary", f"Updated: {data.get('updated_at', 'unknown')}", ""]

            if convergences:
                lines.append("## Convergences (3+ ravens)")
                for c in convergences[:5]:
                    reasons = "; ".join(c.get("reasons", [])[:3])
                    lines.append(f"- **{c['ticker']}**: {c['raven_count']} ravens, {c['avg_conviction']:.2f} avg — {reasons}")
                lines.append("")

            high_conv = [(t, d) for t, d in all_flags.items() if d["count"] < 3 and d["avg_conviction"] >= 0.70]
            high_conv.sort(key=lambda x: -x[1]["avg_conviction"])
            if high_conv:
                lines.append("## High Conviction")
                for ticker, info in high_conv[:5]:
                    reason = info["ravens"][0].get("reason", "") if info["ravens"] else ""
                    lines.append(f"- **{ticker}**: {info['avg_conviction']:.2f} — {reason[:80]}")
                lines.append("")

            summary_path = MEMORY_DIR / "raven_intel_summary.md"
            summary_path.write_text("\n".join(lines), encoding="utf-8")
            logger.info("Generated raven_intel_summary.md from aggregated data")
        except Exception as e:
            logger.debug(f"raven_intel_summary.md generation failed: {e}")

    # ------------------------------------------------------------------
    # B6: Save position snapshot for delta computation
    # ------------------------------------------------------------------

    def _save_position_snapshot(self, broker_data: dict[str, Any]) -> None:
        """Save current prices/VIX for delta computation in next cycle."""
        try:
            import json
            snapshot_path = Path(__file__).parent.parent.parent / "data" / "last_snapshot.json"
            positions = broker_data.get("positions", [])

            # Load previous snapshot for delta computation
            prev: dict[str, Any] = {}
            if snapshot_path.exists():
                try:
                    prev = json.loads(snapshot_path.read_text(encoding="utf-8"))
                except Exception:
                    pass

            prev_prices = prev.get("prices", {})
            current_prices: dict[str, float] = {}
            deltas: dict[str, dict] = {}

            for pos in positions:
                sym = pos.get("symbol", "?")
                price = float(pos.get("current_price", 0))
                current_prices[sym] = price
                if sym in prev_prices and prev_prices[sym] > 0:
                    change_pct = (price - prev_prices[sym]) / prev_prices[sym] * 100
                    deltas[sym] = {"price_change_pct": round(change_pct, 2)}

            vix = self.current_vix
            vix_delta = None
            if vix is not None and prev.get("vix") is not None:
                vix_delta = round(vix - prev["vix"], 2)

            snapshot = {
                "prices": current_prices,
                "vix": vix,
                "deltas": deltas,
                "vix_delta": vix_delta,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        except Exception as e:
            logger.debug(f"Snapshot save failed: {e}")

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

