"""
Woden Trading Assistant - Approval Gate

Supervised mode gate: no trade executes without explicit user approval.
Full implementation with asyncio.Event-based waiting, configurable timeout,
WebSocket push, and approval source tracking.
"""

import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

logger = logging.getLogger(__name__)

# Tools that require user approval before execution
GATED_TOOLS: set[str] = {"place_order", "place_option_order", "cancel_order"}

# Timeout from env — cannot be changed via API or agent
TRADE_APPROVAL_TIMEOUT_MINUTES = int(
    os.environ.get("TRADE_APPROVAL_TIMEOUT_MINUTES", "10")
)

# Delay before forwarding unanswered proposals to mobile (minutes)
MOBILE_FORWARD_DELAY_MINUTES = int(
    os.environ.get("MOBILE_FORWARD_DELAY_MINUTES", "0")
)


@dataclass
class Proposal:
    """A pending trade proposal awaiting user approval."""

    id: str
    tool_name: str
    tool_input: dict[str, Any]
    created_at: float
    expires_at: float
    status: str = "pending"  # pending | approved | rejected | expired
    approved_by: str | None = None  # 'ui' | 'telegram' | None
    approved_at: float | None = None
    rejection_reason: str | None = None
    mobile_forwarded: bool = False
    # asyncio.Event set when user responds (approve/reject) or timeout fires
    _resolved: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    # Task handle for the mobile forward timer (so it can be cancelled)
    _mobile_timer: asyncio.Task | None = field(default=None, repr=False)


class ApprovalGate:
    """
    Supervised approval gate for trade execution.

    Every tool call passes through `requires_approval()`. If gated,
    `create_proposal()` stores the request, emits an approval_required
    event via WebSocket, and returns an asyncio.Event the caller can
    await. The user approves/rejects via the UI or Telegram.
    """

    def __init__(
        self,
        websocket_broadcast: Callable[[str, dict], Awaitable[None]] | None = None,
        mobile_forward: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self._proposals: dict[str, Proposal] = {}
        self._broadcast = websocket_broadcast
        self._mobile_forward = mobile_forward

    # ------------------------------------------------------------------
    # Proposal TTL cleanup
    # ------------------------------------------------------------------

    _PROPOSAL_TTL_SECONDS = 15 * 60  # 15 minutes

    def _sweep_stale_proposals(self) -> None:
        """Auto-expire proposals older than TTL and clean up resolved ones."""
        now = time.time()
        stale_ids = []
        for pid, p in self._proposals.items():
            if p.status == "pending" and now - p.created_at > self._PROPOSAL_TTL_SECONDS:
                p.status = "expired"
                p._resolved.set()
                stale_ids.append(pid)
                logger.info(f"Approval gate: proposal {pid} auto-expired (TTL)")
            elif p.status in ("approved", "rejected", "expired") and now - p.created_at > self._PROPOSAL_TTL_SECONDS:
                stale_ids.append(pid)
        for pid in stale_ids:
            if self._proposals[pid].status != "pending":
                del self._proposals[pid]

    # ------------------------------------------------------------------
    # Core API
    # ------------------------------------------------------------------

    def requires_approval(self, tool_name: str) -> bool:
        """Check whether a tool call must go through the approval gate."""
        return tool_name in GATED_TOOLS

    async def create_proposal(self, tool_name: str, tool_input: dict) -> dict:
        """
        Create a pending proposal and emit approval_required via WebSocket.

        Returns a dict suitable for the agent's `pending_approval` response.
        The dict includes an `_event` key (asyncio.Event) that the agent
        loop can await for resolution.
        """
        # Sweep stale proposals on every create
        self._sweep_stale_proposals()

        # Dedup check: reject if similar proposal submitted recently
        if tool_name in ("place_order", "place_option_order"):
            try:
                from backend.utils.deduplication import get_deduplicator
                dedup = get_deduplicator()
                symbol = tool_input.get("ticker") or tool_input.get("symbol") or ""
                side = tool_input.get("action", "")
                order_type = tool_input.get("order_type", "market")
                quantity = int(tool_input.get("quantity", 0))
                limit_price = tool_input.get("limit_price")
                result = dedup.check(symbol, side, order_type, quantity, limit_price)
                if result.is_duplicate:
                    return {
                        "status": "rejected",
                        "reason": f"Duplicate proposal blocked: {result.reason}",
                        "existing_proposal_id": result.existing_proposal_id,
                    }
            except Exception as e:
                logger.debug(f"Dedup check failed (non-blocking): {e}")

        proposal_id = str(uuid.uuid4())
        now = time.time()
        expires_at = now + TRADE_APPROVAL_TIMEOUT_MINUTES * 60

        proposal = Proposal(
            id=proposal_id,
            tool_name=tool_name,
            tool_input=tool_input,
            created_at=now,
            expires_at=expires_at,
        )
        self._proposals[proposal_id] = proposal

        # Register with deduplicator after creation
        if tool_name in ("place_order", "place_option_order"):
            try:
                from backend.utils.deduplication import get_deduplicator
                dedup = get_deduplicator()
                symbol = tool_input.get("ticker") or tool_input.get("symbol") or ""
                side = tool_input.get("action", "")
                order_type = tool_input.get("order_type", "market")
                quantity = int(tool_input.get("quantity", 0))
                limit_price = tool_input.get("limit_price")
                dedup.register(proposal_id, symbol, side, order_type, quantity, limit_price)
            except Exception:
                pass

        logger.info(
            f"Approval gate: created proposal {proposal_id} "
            f"for {tool_name}({tool_input}), "
            f"expires in {TRADE_APPROVAL_TIMEOUT_MINUTES}m"
        )

        # Start background timeout task
        asyncio.create_task(self._timeout_watcher(proposal_id))

        # Start mobile forward timer (fires if UI doesn't respond in time)
        if self._mobile_forward:
            proposal._mobile_timer = asyncio.create_task(
                self._mobile_forward_timer(proposal_id)
            )

        # Flatten option-specific fields for frontend
        is_option = "call_put" in tool_input
        option_fields: dict[str, Any] = {}
        if is_option:
            ey = tool_input.get("expiry_year", "?")
            em = tool_input.get("expiry_month", "?")
            ed = tool_input.get("expiry_day", "?")
            option_fields = {
                "isOption": True,
                "callPut": tool_input.get("call_put", ""),
                "strikePrice": tool_input.get("strike_price"),
                "expiry": (
                    f"{ey}-{int(em):02d}-{int(ed):02d}"
                    if isinstance(em, int) else f"{ey}-{em}-{ed}"
                ),
            }

        # Broadcast approval_required event via WebSocket
        event_payload = {
            "proposal_id": proposal_id,
            "tool_name": tool_name,
            "order": tool_input,           # keep nested for backward compat
            "message": _build_message(tool_input),
            "created_at": now,
            "expires_at": expires_at,
            "timeout_minutes": TRADE_APPROVAL_TIMEOUT_MINUTES,
            # Flatten tool_input fields to top level so frontend can read directly
            **tool_input,
            **option_fields,
        }
        if self._broadcast:
            try:
                await self._broadcast("approval_required", event_payload)
            except Exception as e:
                logger.error(f"Failed to broadcast approval_required: {e}")

        return {
            "status": "pending_approval",
            "proposal_id": proposal_id,
            "tool_name": tool_name,
            "order": tool_input,
            "message": event_payload["message"],
            "expires_at": expires_at,
            "_event": proposal._resolved,
        }

    async def wait_for_resolution(
        self,
        proposal_id: str,
        timeout: float | None = None,
    ) -> dict:
        """
        Wait for a proposal to be resolved (approved, rejected, or expired).

        Uses asyncio.Event — does NOT block the thread or poll the DB.

        Returns a dict with status + details.
        """
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            return {"status": "not_found", "proposal_id": proposal_id}

        effective_timeout = timeout or (TRADE_APPROVAL_TIMEOUT_MINUTES * 60 + 5)

        try:
            await asyncio.wait_for(
                proposal._resolved.wait(), timeout=effective_timeout
            )
        except asyncio.TimeoutError:
            # Safety net — the _timeout_watcher should have already expired it
            if proposal.status == "pending":
                await self._expire(proposal_id)

        return {
            "status": proposal.status,
            "proposal_id": proposal_id,
            "approved_by": proposal.approved_by,
            "rejection_reason": proposal.rejection_reason,
        }

    # ------------------------------------------------------------------
    # Approve / Reject
    # ------------------------------------------------------------------

    async def approve(
        self,
        proposal_id: str,
        source: str = "ui",
    ) -> bool:
        """
        Mark a proposal as approved.

        Args:
            proposal_id: The proposal UUID.
            source: Who approved — 'ui' or 'telegram'.

        Returns False if proposal not found or not pending.
        """
        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return False

        proposal.status = "approved"
        proposal.approved_by = source
        proposal.approved_at = time.time()
        proposal._resolved.set()

        # Cancel pending mobile forward if UI responded first
        if proposal._mobile_timer and not proposal._mobile_timer.done():
            proposal._mobile_timer.cancel()

        # Commit staged calibration prediction
        try:
            from backend.ml.calibration import commit_staged_prediction
            symbol = proposal.tool_input.get("ticker") or proposal.tool_input.get("symbol") or ""
            if symbol:
                commit_staged_prediction(symbol)
        except Exception as e:
            logger.debug(f"Calibration commit skipped: {e}")

        logger.info(
            f"Approval gate: proposal {proposal_id} approved by {source}"
        )

        # Broadcast resolution
        if self._broadcast:
            try:
                await self._broadcast("approval_resolved", {
                    "proposal_id": proposal_id,
                    "status": "approved",
                    "source": source,
                    "timestamp": proposal.approved_at,
                })
            except Exception as e:
                logger.error(f"Failed to broadcast approval_resolved: {e}")

        return True

    async def reject(
        self,
        proposal_id: str,
        reason: str = "User rejected",
        source: str = "ui",
    ) -> bool:
        """
        Mark a proposal as rejected.

        Returns False if proposal not found or not pending.
        """
        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return False

        proposal.status = "rejected"
        proposal.rejection_reason = reason
        proposal.approved_by = source
        proposal.approved_at = time.time()
        proposal._resolved.set()

        # Cancel pending mobile forward if UI responded first
        if proposal._mobile_timer and not proposal._mobile_timer.done():
            proposal._mobile_timer.cancel()

        logger.info(
            f"Approval gate: proposal {proposal_id} rejected by {source}: {reason}"
        )

        if self._broadcast:
            try:
                await self._broadcast("approval_resolved", {
                    "proposal_id": proposal_id,
                    "status": "rejected",
                    "reason": reason,
                    "source": source,
                    "timestamp": proposal.approved_at,
                })
            except Exception as e:
                logger.error(f"Failed to broadcast approval_resolved: {e}")

        return True

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def get_proposal(self, proposal_id: str) -> Proposal | None:
        return self._proposals.get(proposal_id)

    def get_pending_proposals(self) -> list[dict]:
        """Return all proposals still awaiting user decision."""
        return [
            {
                "proposal_id": p.id,
                "tool_name": p.tool_name,
                "order": p.tool_input,
                "created_at": p.created_at,
                "expires_at": p.expires_at,
                "message": _build_message(p.tool_input),
            }
            for p in self._proposals.values()
            if p.status == "pending"
        ]

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _timeout_watcher(self, proposal_id: str) -> None:
        """Background task that expires a proposal after timeout."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            return

        remaining = proposal.expires_at - time.time()
        if remaining > 0:
            await asyncio.sleep(remaining)

        if proposal.status == "pending":
            await self._expire(proposal_id)

    async def _expire(self, proposal_id: str) -> None:
        """Expire a pending proposal."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return

        proposal.status = "expired"
        proposal._resolved.set()

        logger.info(f"Approval gate: proposal {proposal_id} expired")

        if self._broadcast:
            try:
                await self._broadcast("approval_resolved", {
                    "proposal_id": proposal_id,
                    "status": "expired",
                    "timestamp": time.time(),
                })
            except Exception as e:
                logger.error(f"Failed to broadcast approval expiry: {e}")

    async def _mobile_forward_timer(self, proposal_id: str) -> None:
        """Wait MOBILE_FORWARD_DELAY_MINUTES, then forward to mobile if still pending."""
        try:
            await asyncio.sleep(MOBILE_FORWARD_DELAY_MINUTES * 60)
        except asyncio.CancelledError:
            return

        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return

        if self._mobile_forward:
            try:
                await self._mobile_forward(proposal_id, proposal.tool_input)
                proposal.mobile_forwarded = True
                logger.info(
                    f"Approval gate: forwarded proposal {proposal_id} to Telegram "
                    f"(no UI response after {MOBILE_FORWARD_DELAY_MINUTES}m)"
                )
            except Exception as e:
                logger.error(f"Failed to forward proposal to Telegram: {e}")

    def set_mobile_forward(
        self, callback: Callable[[str, dict[str, Any]], Awaitable[None]]
    ) -> None:
        """Set the mobile forward callback (for late wiring during startup)."""
        self._mobile_forward = callback


def _build_message(tool_input: dict) -> str:
    """Build a human-readable summary from order input."""
    # Cancel order (has order_id key, no action/quantity)
    if "order_id" in tool_input and "action" not in tool_input:
        return f"Cancel order #{tool_input['order_id']}"

    action = tool_input.get("action", "trade")
    quantity = tool_input.get("quantity", "?")
    order_type = tool_input.get("order_type", "market")
    limit_price = tool_input.get("limit_price")
    stop_price = tool_input.get("stop_price")
    duration = tool_input.get("duration", "day")

    # Option order (has call_put key)
    if "call_put" in tool_input:
        symbol = tool_input.get("symbol", "???")
        call_put = tool_input.get("call_put", "").upper()
        strike = tool_input.get("strike_price", "?")
        expiry_y = tool_input.get("expiry_year", "?")
        expiry_m = tool_input.get("expiry_month", "?")
        expiry_d = tool_input.get("expiry_day", "?")
        expiry_str = f"{expiry_y}-{int(expiry_m):02d}-{int(expiry_d):02d}" if isinstance(expiry_m, int) else f"{expiry_y}-{expiry_m}-{expiry_d}"

        verb_map = {
            "buy_open": "Buy to open",
            "sell_close": "Sell to close",
            "buy_close": "Buy to close",
            "sell_open": "Sell to open",
        }
        verb = verb_map.get(action, "Trade")

        parts = [f"{verb} {quantity} {symbol} ${strike} {call_put} exp {expiry_str}"]

        price_parts = []
        if limit_price:
            price_parts.append(f"limit ${limit_price}")
        if stop_price:
            price_parts.append(f"stop ${stop_price}")

        if price_parts:
            parts.append(f"({order_type} — {', '.join(price_parts)})")
        else:
            parts.append(f"({order_type})")

        if duration and duration != "day":
            parts.append(f"[{duration.upper()}]")

        return " ".join(parts)

    # Stock order
    ticker = tool_input.get("ticker", "???")

    verb_map = {
        "buy": "Buy",
        "sell": "Sell",
        "sell_short": "Short sell",
        "buy_to_cover": "Buy to cover",
    }
    verb = verb_map.get(action, "Trade")

    parts = [f"{verb} {quantity} shares of {ticker}"]

    price_parts = []
    if limit_price:
        price_parts.append(f"limit ${limit_price}")
    if stop_price:
        price_parts.append(f"stop ${stop_price}")

    if price_parts:
        parts.append(f"({order_type} — {', '.join(price_parts)})")
    else:
        parts.append(f"({order_type})")

    if duration and duration != "day":
        parts.append(f"[{duration.upper()}]")

    return " ".join(parts)
