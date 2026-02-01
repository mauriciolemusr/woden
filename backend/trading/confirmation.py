"""
Woden Trading Assistant - Confirmation Flow

Handles trade proposal confirmation workflow including timeout management,
user response matching, and state transitions.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional, Callable, Awaitable
from enum import Enum

from backend.models.enums import OrderStatus, ConfirmationStatus

if TYPE_CHECKING:
    from backend.db.repositories.memory_repo import MemoryRepository

logger = logging.getLogger(__name__)


class ConfirmationAction(str, Enum):
    """User actions for trade confirmation."""
    CONFIRM = "confirm"
    REJECT = "reject"
    MODIFY = "modify"


@dataclass
class ConfirmationRequest:
    """A pending confirmation request."""
    proposal_id: str
    symbol: str
    side: str
    quantity: int
    price: Optional[float]
    confidence: float
    created_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None
    status: ConfirmationStatus = ConfirmationStatus.PENDING
    user_response: Optional[str] = None
    response_at: Optional[datetime] = None
    channel: Optional[str] = None

    def __post_init__(self):
        if self.expires_at is None:
            # Default 10 minute timeout
            self.expires_at = self.created_at + timedelta(seconds=600)

    def is_expired(self) -> bool:
        """Check if this confirmation request has expired."""
        if self.expires_at is None:
            return False
        return datetime.utcnow() > self.expires_at

    def time_remaining(self) -> float:
        """Get remaining time in seconds until expiry."""
        if self.expires_at is None:
            return float('inf')
        delta = self.expires_at - datetime.utcnow()
        return max(0, delta.total_seconds())


@dataclass
class ConfirmationResult:
    """Result of a confirmation flow."""
    proposal_id: str
    action: ConfirmationAction
    success: bool
    reason: Optional[str] = None
    modifications: Optional[dict] = None
    response_time_seconds: Optional[float] = None


class ConfirmationMatcher:
    """
    Matches user responses to confirmation actions.

    Uses fuzzy matching to handle variations in user responses.
    """

    # Keywords that indicate confirmation
    CONFIRM_KEYWORDS = {
        "yes", "y", "confirm", "confirmed", "ok", "okay", "do it",
        "execute", "go", "approve", "approved", "accept", "yep", "yeah",
        "affirmative", "proceed", "buy", "sell", "trade"
    }

    # Keywords that indicate rejection
    REJECT_KEYWORDS = {
        "no", "n", "reject", "rejected", "cancel", "cancelled",
        "stop", "abort", "decline", "declined", "nope", "nah",
        "negative", "pass", "skip", "deny", "denied"
    }

    # Keywords that indicate modification request
    MODIFY_KEYWORDS = {
        "modify", "change", "adjust", "update", "edit",
        "different", "less", "more", "lower", "higher"
    }

    @classmethod
    def match(cls, response: str) -> Optional[ConfirmationAction]:
        """
        Match a user response to a confirmation action.

        Args:
            response: User's response text

        Returns:
            ConfirmationAction or None if no match
        """
        if not response:
            return None

        # Normalize response
        normalized = response.lower().strip()

        # Check for exact matches first
        if normalized in cls.CONFIRM_KEYWORDS:
            return ConfirmationAction.CONFIRM

        if normalized in cls.REJECT_KEYWORDS:
            return ConfirmationAction.REJECT

        if normalized in cls.MODIFY_KEYWORDS:
            return ConfirmationAction.MODIFY

        # Check for partial matches (word in response)
        words = set(normalized.split())

        if words & cls.CONFIRM_KEYWORDS:
            return ConfirmationAction.CONFIRM

        if words & cls.REJECT_KEYWORDS:
            return ConfirmationAction.REJECT

        if words & cls.MODIFY_KEYWORDS:
            return ConfirmationAction.MODIFY

        return None

    @classmethod
    def get_confidence(cls, response: str) -> float:
        """
        Get confidence score for the match.

        Args:
            response: User's response text

        Returns:
            Confidence score 0.0 to 1.0
        """
        if not response:
            return 0.0

        normalized = response.lower().strip()

        # Exact match = high confidence
        all_keywords = cls.CONFIRM_KEYWORDS | cls.REJECT_KEYWORDS | cls.MODIFY_KEYWORDS
        if normalized in all_keywords:
            return 1.0

        # Partial match = medium confidence
        words = set(normalized.split())
        if words & all_keywords:
            return 0.8

        return 0.0


class ConfirmationFlow:
    """
    Manages the confirmation flow for trade proposals.

    Handles:
    - Creating confirmation requests
    - Timeout management
    - Processing user responses
    - State transitions
    """

    def __init__(
        self,
        timeout_seconds: int = 600,
        on_confirmed: Optional[Callable[[str], Awaitable[None]]] = None,
        on_rejected: Optional[Callable[[str, str], Awaitable[None]]] = None,
        on_expired: Optional[Callable[[str], Awaitable[None]]] = None,
    ):
        self.timeout_seconds = timeout_seconds
        self.on_confirmed = on_confirmed
        self.on_rejected = on_rejected
        self.on_expired = on_expired
        self._pending: dict[str, ConfirmationRequest] = {}
        self._timeout_tasks: dict[str, asyncio.Task] = {}

    def create_request(
        self,
        proposal_id: str,
        symbol: str,
        side: str,
        quantity: int,
        price: Optional[float] = None,
        confidence: float = 0.0,
        timeout_seconds: Optional[int] = None,
        channel: Optional[str] = None,
    ) -> ConfirmationRequest:
        """
        Create a new confirmation request.

        Args:
            proposal_id: Unique proposal ID
            symbol: Trading symbol
            side: BUY or SELL
            quantity: Number of shares
            price: Limit price (optional)
            confidence: AI confidence score
            timeout_seconds: Override default timeout
            channel: Messaging channel

        Returns:
            ConfirmationRequest instance
        """
        timeout = timeout_seconds or self.timeout_seconds
        expires_at = datetime.utcnow() + timedelta(seconds=timeout)

        request = ConfirmationRequest(
            proposal_id=proposal_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            confidence=confidence,
            expires_at=expires_at,
            channel=channel,
        )

        self._pending[proposal_id] = request
        return request

    async def start_timeout(self, proposal_id: str) -> None:
        """Start timeout monitoring for a confirmation request."""
        request = self._pending.get(proposal_id)
        if not request:
            return

        # Cancel existing timeout if any
        if proposal_id in self._timeout_tasks:
            self._timeout_tasks[proposal_id].cancel()

        async def timeout_handler():
            try:
                remaining = request.time_remaining()
                if remaining > 0:
                    await asyncio.sleep(remaining)

                # Check if still pending
                if proposal_id in self._pending:
                    await self.expire(proposal_id)
            except asyncio.CancelledError:
                pass

        self._timeout_tasks[proposal_id] = asyncio.create_task(timeout_handler())

    def get_pending(self, proposal_id: str) -> Optional[ConfirmationRequest]:
        """Get a pending confirmation request."""
        return self._pending.get(proposal_id)

    def get_all_pending(self) -> list[ConfirmationRequest]:
        """Get all pending confirmation requests."""
        return list(self._pending.values())

    async def process_response(
        self,
        proposal_id: str,
        response: str,
        channel: Optional[str] = None,
    ) -> ConfirmationResult:
        """
        Process a user response for a confirmation request.

        Args:
            proposal_id: The proposal ID
            response: User's response text
            channel: Channel the response came from

        Returns:
            ConfirmationResult with the outcome
        """
        request = self._pending.get(proposal_id)

        if not request:
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.REJECT,
                success=False,
                reason="Proposal not found or already processed",
            )

        if request.is_expired():
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.REJECT,
                success=False,
                reason="Proposal has expired",
            )

        # Match the response
        action = ConfirmationMatcher.match(response)

        if action is None:
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.REJECT,
                success=False,
                reason=f"Could not understand response: {response}",
            )

        # Calculate response time
        response_time = (datetime.utcnow() - request.created_at).total_seconds()

        # Update request
        request.user_response = response
        request.response_at = datetime.utcnow()
        request.channel = channel or request.channel

        if action == ConfirmationAction.CONFIRM:
            return await self.confirm(proposal_id, response_time)
        elif action == ConfirmationAction.REJECT:
            return await self.reject(proposal_id, response, response_time)
        else:
            # Modify - for now treat as needing more info
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.MODIFY,
                success=True,
                reason="Modification requested - awaiting details",
                response_time_seconds=response_time,
            )

    async def confirm(
        self,
        proposal_id: str,
        response_time: Optional[float] = None,
    ) -> ConfirmationResult:
        """Confirm a proposal."""
        request = self._pending.pop(proposal_id, None)
        self._cancel_timeout(proposal_id)

        if not request:
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.CONFIRM,
                success=False,
                reason="Proposal not found",
            )

        request.status = ConfirmationStatus.CONFIRMED

        if self.on_confirmed:
            await self.on_confirmed(proposal_id)

        return ConfirmationResult(
            proposal_id=proposal_id,
            action=ConfirmationAction.CONFIRM,
            success=True,
            response_time_seconds=response_time,
        )

    async def reject(
        self,
        proposal_id: str,
        reason: str = "",
        response_time: Optional[float] = None,
    ) -> ConfirmationResult:
        """Reject a proposal."""
        request = self._pending.pop(proposal_id, None)
        self._cancel_timeout(proposal_id)

        if not request:
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.REJECT,
                success=False,
                reason="Proposal not found",
            )

        request.status = ConfirmationStatus.REJECTED

        if self.on_rejected:
            await self.on_rejected(proposal_id, reason)

        return ConfirmationResult(
            proposal_id=proposal_id,
            action=ConfirmationAction.REJECT,
            success=True,
            reason=reason,
            response_time_seconds=response_time,
        )

    async def expire(self, proposal_id: str) -> ConfirmationResult:
        """Expire a proposal due to timeout."""
        request = self._pending.pop(proposal_id, None)
        self._cancel_timeout(proposal_id)

        if not request:
            return ConfirmationResult(
                proposal_id=proposal_id,
                action=ConfirmationAction.REJECT,
                success=False,
                reason="Proposal not found",
            )

        request.status = ConfirmationStatus.EXPIRED

        if self.on_expired:
            await self.on_expired(proposal_id)

        return ConfirmationResult(
            proposal_id=proposal_id,
            action=ConfirmationAction.REJECT,
            success=True,
            reason="Expired due to timeout",
        )

    def _cancel_timeout(self, proposal_id: str) -> None:
        """Cancel a timeout task."""
        task = self._timeout_tasks.pop(proposal_id, None)
        if task and not task.done():
            task.cancel()

    async def cleanup(self) -> None:
        """Clean up all pending requests and timeout tasks."""
        for task in self._timeout_tasks.values():
            if not task.done():
                task.cancel()
        self._timeout_tasks.clear()
        self._pending.clear()


async def write_trade_decision_memory(
    memory_repo: "MemoryRepository",
    proposal_id: str,
    symbol: str,
    side: str,
    quantity: int,
    action: ConfirmationAction,
    confidence: float,
    reason: str | None = None,
    response_time_seconds: float | None = None,
) -> None:
    """
    Write a memory entry for a trade decision.

    This captures the decision context for future reference,
    allowing Woden to learn from past confirmations/rejections.

    Args:
        memory_repo: MemoryRepository instance for database access.
        proposal_id: The proposal ID.
        symbol: Trading symbol.
        side: BUY or SELL.
        quantity: Number of shares.
        action: The confirmation action taken.
        confidence: AI confidence score for the original proposal.
        reason: Optional reason for rejection.
        response_time_seconds: Time taken to respond.
    """
    if action == ConfirmationAction.CONFIRM:
        category = "decision"
        content = (
            f"Trade confirmed: {side} {quantity} shares of {symbol} "
            f"(confidence: {confidence:.0%})"
        )
        if response_time_seconds:
            content += f". Response time: {response_time_seconds:.1f}s"
        summary = f"Confirmed {side} {symbol}"
        importance = 0.7
    elif action == ConfirmationAction.REJECT:
        category = "decision"
        content = (
            f"Trade rejected: {side} {quantity} shares of {symbol} "
            f"(confidence: {confidence:.0%})"
        )
        if reason:
            content += f". Reason: {reason}"
        summary = f"Rejected {side} {symbol}"
        importance = 0.6
    else:
        # Modification request - lower importance
        category = "preference"
        content = f"Modification requested for {side} {symbol}"
        summary = f"Modification {symbol}"
        importance = 0.4

    metadata = {
        "proposal_id": proposal_id,
        "side": side,
        "quantity": quantity,
        "confidence": confidence,
        "action": action.value,
    }
    if response_time_seconds:
        metadata["response_time_seconds"] = response_time_seconds

    try:
        await memory_repo.write(
            category=category,
            content=content,
            summary=summary,
            symbol=symbol,
            metadata=metadata,
            importance=importance,
        )
        logger.info(f"Wrote trade decision memory for {symbol}: {action.value}")
    except Exception as e:
        logger.warning(f"Failed to write trade decision memory: {e}")


async def write_user_preference_memory(
    memory_repo: "MemoryRepository",
    preference_type: str,
    content: str,
    symbol: str | None = None,
    importance: float = 0.6,
) -> None:
    """
    Write a memory entry for a user preference.

    Use this when the user expresses preferences about trading,
    such as risk tolerance, preferred sectors, or timing preferences.

    Args:
        memory_repo: MemoryRepository instance for database access.
        preference_type: Type of preference (e.g., "risk", "sector", "timing").
        content: The preference content.
        symbol: Optional associated symbol.
        importance: Importance score (default 0.6).
    """
    summary = f"User preference: {preference_type}"

    try:
        await memory_repo.write(
            category="preference",
            content=content,
            summary=summary,
            symbol=symbol,
            metadata={"preference_type": preference_type},
            importance=importance,
        )
        logger.info(f"Wrote user preference memory: {preference_type}")
    except Exception as e:
        logger.warning(f"Failed to write user preference memory: {e}")
