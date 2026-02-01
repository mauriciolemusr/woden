"""
Woden Trading Assistant - Trade Proposal Generation

Handles creation and management of trade proposals.
"""
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Protocol, runtime_checkable, TYPE_CHECKING
import uuid
import hashlib
import logging

from backend.models import (
    TradeProposal, TradeRationale, StopLoss, TakeProfit, TakeProfitTarget,
    OrderSide, OrderType, OrderStatus, TriggerType, StopType, Quote
)
from backend.trading.state_machine import OrderStateMachine, OrderState

if TYPE_CHECKING:
    from backend.db.repositories import TradeRepository


logger = logging.getLogger(__name__)


class ProposalError(Exception):
    """Base exception for proposal-related errors."""
    pass


class ProposalValidationError(ProposalError):
    """Raised when proposal validation fails."""
    pass


class ProposalExpiredError(ProposalError):
    """Raised when a proposal has expired."""
    pass


@runtime_checkable
class QuoteProvider(Protocol):
    """Protocol for getting quotes."""

    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """Get current quote for a symbol."""
        ...


def generate_fingerprint(
    symbol: str,
    side: OrderSide,
    quantity: int,
    order_type: OrderType,
) -> str:
    """
    Generate a fingerprint for deduplication.

    Args:
        symbol: Ticker symbol
        side: Buy or sell
        quantity: Number of shares
        order_type: Order type

    Returns:
        SHA256 fingerprint string
    """
    data = f"{symbol.upper()}:{side.value}:{quantity}:{order_type.value}"
    return hashlib.sha256(data.encode()).hexdigest()


class ProposalBuilder:
    """
    Builder for creating trade proposals with validation.

    Provides fluent interface for constructing valid proposals.
    """

    def __init__(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
        order_type: OrderType = OrderType.MARKET
    ):
        self._symbol = symbol.upper()
        self._side = side
        self._quantity = quantity
        self._order_type = order_type
        self._limit_price: Optional[Decimal] = None
        self._stop_price: Optional[Decimal] = None
        self._stop_loss: Optional[StopLoss] = None
        self._take_profit: Optional[TakeProfit] = None
        self._rationale: Optional[TradeRationale] = None
        self._entry_price: Optional[Decimal] = None
        self._trigger_type: TriggerType = TriggerType.MANUAL
        self._expires_in: int = 600  # Default 10 minutes

    def with_limit_price(self, price: Decimal) -> "ProposalBuilder":
        """Set limit price for limit orders."""
        self._limit_price = price
        if self._order_type == OrderType.MARKET:
            self._order_type = OrderType.LIMIT
        return self

    def with_stop_price(self, price: Decimal) -> "ProposalBuilder":
        """Set stop trigger price for stop orders."""
        self._stop_price = price
        return self

    def with_stop_loss(
        self,
        stop_type: StopType,
        price: Optional[Decimal] = None,
        percentage: Optional[Decimal] = None,
        trail_amount: Optional[Decimal] = None
    ) -> "ProposalBuilder":
        """Configure stop loss."""
        self._stop_loss = StopLoss(
            stop_type=stop_type,
            price=price,
            percentage=percentage,
            trail_amount=trail_amount
        )
        return self

    def with_take_profit(self, *targets: tuple[Decimal, Decimal]) -> "ProposalBuilder":
        """
        Configure take profit targets.

        Args:
            targets: Tuples of (price, percentage) for each target
        """
        tp_targets = [
            TakeProfitTarget(price=price, percentage=pct)
            for price, pct in targets
        ]
        self._take_profit = TakeProfit(targets=tp_targets)
        return self

    def with_rationale(
        self,
        thesis: str,
        catalysts: list[str],
        risks: list[str],
        confidence: float,
        strategy_name: str
    ) -> "ProposalBuilder":
        """Set AI-generated rationale."""
        self._rationale = TradeRationale(
            thesis=thesis,
            catalysts=catalysts,
            risks=risks,
            confidence=Decimal(str(confidence)),
            strategy_name=strategy_name
        )
        return self

    def with_entry_price(self, price: Decimal) -> "ProposalBuilder":
        """Set current entry price at proposal time."""
        self._entry_price = price
        return self

    def with_trigger_type(self, trigger: TriggerType) -> "ProposalBuilder":
        """Set what triggered this proposal."""
        self._trigger_type = trigger
        return self

    def with_expiry(self, seconds: int) -> "ProposalBuilder":
        """Set expiry time in seconds."""
        self._expires_in = seconds
        return self

    def validate(self) -> list[str]:
        """
        Validate the proposal configuration.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        if self._quantity <= 0:
            errors.append("Quantity must be positive")

        if self._order_type == OrderType.LIMIT and self._limit_price is None:
            errors.append("Limit price required for limit orders")

        if self._order_type in (OrderType.STOP, OrderType.STOP_LIMIT) and self._stop_price is None:
            errors.append("Stop price required for stop orders")

        if self._stop_loss:
            if self._stop_loss.stop_type == StopType.FIXED_PRICE and not self._stop_loss.price:
                errors.append("Stop loss price required for fixed price stop")
            if self._stop_loss.stop_type == StopType.PERCENTAGE and not self._stop_loss.percentage:
                errors.append("Stop loss percentage required for percentage stop")
            if self._stop_loss.stop_type == StopType.TRAILING and not self._stop_loss.trail_amount:
                errors.append("Trail amount required for trailing stop")

        if self._take_profit and not self._take_profit.targets:
            errors.append("Take profit requires at least one target")

        return errors

    def build(self) -> TradeProposal:
        """
        Build and return the trade proposal.

        Raises:
            ProposalValidationError: If validation fails
        """
        errors = self.validate()
        if errors:
            raise ProposalValidationError("; ".join(errors))

        now = datetime.utcnow()

        return TradeProposal.create(
            symbol=self._symbol,
            side=self._side,
            order_type=self._order_type,
            quantity=self._quantity,
            limit_price=self._limit_price,
            stop_price=self._stop_price,
            stop_loss=self._stop_loss,
            take_profit=self._take_profit,
            rationale=self._rationale,
            entry_price_at_proposal=self._entry_price,
            trigger_type=self._trigger_type,
            expires_in_seconds=self._expires_in
        )


class ProposalManager:
    """
    Manages trade proposals throughout their lifecycle.

    Handles storage, retrieval, state transitions, and expiry.
    Supports both in-memory storage and database persistence via TradeRepository.
    """

    def __init__(
        self,
        confirmation_timeout: int = 600,
        quote_provider: Optional[QuoteProvider] = None,
        trade_repo: Optional["TradeRepository"] = None,
    ):
        """
        Initialize ProposalManager.

        Args:
            confirmation_timeout: Seconds before proposal expires
            quote_provider: Provider for getting current quotes
            trade_repo: Repository for database persistence (optional)
        """
        # In-memory cache for fast access and state machines
        self._proposals: dict[str, TradeProposal] = {}
        self._states: dict[str, OrderState] = {}
        self._confirmation_timeout = confirmation_timeout
        self._quote_provider = quote_provider
        self._trade_repo = trade_repo

    def set_trade_repo(self, trade_repo: "TradeRepository") -> None:
        """Set the trade repository for database persistence."""
        self._trade_repo = trade_repo

    async def create_proposal(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
        order_type: OrderType = OrderType.MARKET,
        limit_price: Optional[Decimal] = None,
        stop_loss: Optional[StopLoss] = None,
        take_profit: Optional[TakeProfit] = None,
        rationale: Optional[TradeRationale] = None,
        trigger_type: TriggerType = TriggerType.MANUAL,
    ) -> TradeProposal:
        """
        Create a new trade proposal.

        Args:
            symbol: Ticker symbol
            side: Buy or sell
            quantity: Number of shares
            order_type: Order type
            limit_price: Limit price for limit orders
            stop_loss: Stop loss configuration
            take_profit: Take profit configuration
            rationale: AI reasoning
            trigger_type: What triggered this proposal

        Returns:
            Created TradeProposal
        """
        # Get current quote for entry price
        entry_price = None
        if self._quote_provider:
            try:
                quote = await self._quote_provider.get_quote(symbol)
                if quote:
                    entry_price = quote.last_price
            except Exception as e:
                logger.warning(f"Failed to get quote for {symbol}: {e}")

        # Build the proposal
        builder = ProposalBuilder(symbol, side, quantity, order_type)

        if limit_price:
            builder.with_limit_price(limit_price)
        if stop_loss:
            builder._stop_loss = stop_loss
        if take_profit:
            builder._take_profit = take_profit
        if rationale:
            builder._rationale = rationale
        if entry_price:
            builder.with_entry_price(entry_price)

        builder.with_trigger_type(trigger_type)
        builder.with_expiry(self._confirmation_timeout)

        proposal = builder.build()

        # Generate fingerprint for deduplication
        fingerprint = generate_fingerprint(symbol, side, quantity, order_type)

        # Persist to database if repository is available
        if self._trade_repo:
            try:
                # Convert rationale to dict for storage
                rationale_dict = None
                if rationale:
                    rationale_dict = {
                        "thesis": rationale.thesis,
                        "catalysts": rationale.catalysts,
                        "risks": rationale.risks,
                        "confidence": str(rationale.confidence),
                        "strategy_name": rationale.strategy_name,
                    }

                await self._trade_repo.create_proposal(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    fingerprint=fingerprint,
                    entry_price=entry_price,
                    stop_loss=stop_loss.price if stop_loss else None,
                    take_profit=take_profit.targets[0].price if take_profit and take_profit.targets else None,
                    rationale=rationale_dict,
                    status=proposal.status.value,
                )
                logger.debug(f"Proposal {proposal.id} persisted to database")
            except Exception as e:
                logger.error(f"Failed to persist proposal to database: {e}")
                # Continue with in-memory storage even if DB fails

        # Create initial state
        state = OrderStateMachine.create(proposal.id)

        # Store in memory
        self._proposals[proposal.id] = proposal
        self._states[proposal.id] = state

        logger.info(f"Created proposal {proposal.id}: {side.value} {quantity} {symbol}")

        return proposal

    def get_proposal(self, proposal_id: str) -> Optional[TradeProposal]:
        """Get a proposal by ID."""
        return self._proposals.get(proposal_id)

    def get_state(self, proposal_id: str) -> Optional[OrderState]:
        """Get the state machine for a proposal."""
        return self._states.get(proposal_id)

    def get_pending_proposals(self) -> list[TradeProposal]:
        """Get all proposals pending confirmation."""
        return [
            p for p in self._proposals.values()
            if p.status == OrderStatus.PENDING_CONFIRMATION and not p.is_expired
        ]

    async def get_pending_proposals_from_db(self) -> list[TradeProposal]:
        """Get all proposals pending confirmation from database."""
        if not self._trade_repo:
            return self.get_pending_proposals()

        try:
            db_proposals = await self._trade_repo.get_pending_proposals()
            # Convert DB models to domain models (simplified)
            return [
                p for p in self._proposals.values()
                if p.status == OrderStatus.PENDING_CONFIRMATION and not p.is_expired
            ]
        except Exception as e:
            logger.error(f"Failed to get pending proposals from DB: {e}")
            return self.get_pending_proposals()

    def get_active_proposals(self) -> list[TradeProposal]:
        """Get all non-terminal proposals."""
        terminal = {
            OrderStatus.FILLED, OrderStatus.CANCELLED,
            OrderStatus.REJECTED, OrderStatus.EXPIRED, OrderStatus.FAILED
        }
        return [p for p in self._proposals.values() if p.status not in terminal]

    async def request_confirmation(self, proposal_id: str) -> TradeProposal:
        """
        Move proposal to pending confirmation status.

        Args:
            proposal_id: The proposal ID

        Returns:
            Updated TradeProposal

        Raises:
            ProposalError: If proposal not found or invalid state
        """
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            raise ProposalError(f"Proposal {proposal_id} not found")

        state = self._states.get(proposal_id)
        if not state:
            raise ProposalError(f"State not found for {proposal_id}")

        # Transition state machine
        new_state = state.transition_to(
            OrderStatus.PENDING_CONFIRMATION,
            reason="Awaiting user confirmation"
        )
        self._states[proposal_id] = new_state

        # Update proposal status
        updated = proposal.with_status(OrderStatus.PENDING_CONFIRMATION)
        self._proposals[proposal_id] = updated

        # Persist status change to database
        if self._trade_repo:
            try:
                from uuid import UUID
                await self._trade_repo.update_status(
                    UUID(proposal_id), OrderStatus.PENDING_CONFIRMATION
                )
            except Exception as e:
                logger.error(f"Failed to update proposal status in DB: {e}")

        logger.info(f"Proposal {proposal_id} now pending confirmation")

        return updated

    async def confirm(self, proposal_id: str, confirmed_by: str = "user") -> TradeProposal:
        """
        Confirm a proposal.

        Args:
            proposal_id: The proposal ID
            confirmed_by: Who confirmed (user, auto, etc.)

        Returns:
            Updated TradeProposal

        Raises:
            ProposalError: If proposal not found or cannot be confirmed
            ProposalExpiredError: If proposal has expired
        """
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            raise ProposalError(f"Proposal {proposal_id} not found")

        if proposal.is_expired:
            raise ProposalExpiredError(f"Proposal {proposal_id} has expired")

        state = self._states.get(proposal_id)
        if not state:
            raise ProposalError(f"State not found for {proposal_id}")

        # Transition state machine
        new_state = state.transition_to(
            OrderStatus.CONFIRMED,
            reason=f"Confirmed by {confirmed_by}"
        )
        self._states[proposal_id] = new_state

        # Update proposal
        updated = proposal.with_status(OrderStatus.CONFIRMED)
        self._proposals[proposal_id] = updated

        # Persist status change to database
        if self._trade_repo:
            try:
                from uuid import UUID
                await self._trade_repo.update_status(
                    UUID(proposal_id), OrderStatus.CONFIRMED
                )
            except Exception as e:
                logger.error(f"Failed to update proposal status in DB: {e}")

        logger.info(f"Proposal {proposal_id} confirmed by {confirmed_by}")

        return updated

    async def reject(self, proposal_id: str, reason: str = "User rejected") -> TradeProposal:
        """
        Reject a proposal.

        Args:
            proposal_id: The proposal ID
            reason: Rejection reason

        Returns:
            Updated TradeProposal
        """
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            raise ProposalError(f"Proposal {proposal_id} not found")

        state = self._states.get(proposal_id)
        if not state:
            raise ProposalError(f"State not found for {proposal_id}")

        # Transition state machine
        new_state = state.transition_to(
            OrderStatus.REJECTED,
            reason=reason
        )
        self._states[proposal_id] = new_state

        # Update proposal
        updated = proposal.with_status(OrderStatus.REJECTED)
        self._proposals[proposal_id] = updated

        # Persist status change to database
        if self._trade_repo:
            try:
                from uuid import UUID
                await self._trade_repo.update_status(
                    UUID(proposal_id), OrderStatus.REJECTED
                )
            except Exception as e:
                logger.error(f"Failed to update proposal status in DB: {e}")

        logger.info(f"Proposal {proposal_id} rejected: {reason}")

        return updated

    async def expire(self, proposal_id: str) -> TradeProposal:
        """
        Expire a proposal due to timeout.

        Args:
            proposal_id: The proposal ID

        Returns:
            Updated TradeProposal
        """
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            raise ProposalError(f"Proposal {proposal_id} not found")

        state = self._states.get(proposal_id)
        if not state:
            raise ProposalError(f"State not found for {proposal_id}")

        # Transition state machine
        new_state = state.transition_to(
            OrderStatus.EXPIRED,
            reason="Confirmation timeout"
        )
        self._states[proposal_id] = new_state

        # Update proposal
        updated = proposal.with_status(OrderStatus.EXPIRED)
        self._proposals[proposal_id] = updated

        # Persist status change to database
        if self._trade_repo:
            try:
                from uuid import UUID
                await self._trade_repo.update_status(
                    UUID(proposal_id), OrderStatus.EXPIRED
                )
            except Exception as e:
                logger.error(f"Failed to update proposal status in DB: {e}")

        logger.info(f"Proposal {proposal_id} expired")

        return updated

    async def check_expired(self) -> list[TradeProposal]:
        """
        Check for and expire any proposals that have timed out.

        Returns:
            List of expired proposals
        """
        expired = []
        for proposal_id, proposal in list(self._proposals.items()):
            if proposal.is_expired and proposal.status == OrderStatus.PENDING_CONFIRMATION:
                try:
                    expired_proposal = await self.expire(proposal_id)
                    expired.append(expired_proposal)
                except Exception as e:
                    logger.error(f"Failed to expire proposal {proposal_id}: {e}")
        return expired

    async def mark_submitted(self, proposal_id: str, broker_order_id: Optional[str] = None) -> TradeProposal:
        """
        Mark a proposal as submitted to the broker.

        Args:
            proposal_id: The proposal ID
            broker_order_id: ID assigned by broker

        Returns:
            Updated TradeProposal
        """
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            raise ProposalError(f"Proposal {proposal_id} not found")

        state = self._states.get(proposal_id)
        if not state:
            raise ProposalError(f"State not found for {proposal_id}")

        # Transition state machine
        metadata = {"broker_order_id": broker_order_id} if broker_order_id else {}
        new_state = state.transition_to(
            OrderStatus.SUBMITTED,
            reason="Submitted to broker",
            metadata=metadata
        )
        self._states[proposal_id] = new_state

        # Update proposal
        updated = proposal.with_status(OrderStatus.SUBMITTED)
        self._proposals[proposal_id] = updated

        # Persist status change to database
        if self._trade_repo:
            try:
                from uuid import UUID
                await self._trade_repo.update_status(
                    UUID(proposal_id), OrderStatus.SUBMITTED
                )
            except Exception as e:
                logger.error(f"Failed to update proposal status in DB: {e}")

        logger.info(f"Proposal {proposal_id} submitted to broker")

        return updated

    def remove(self, proposal_id: str) -> None:
        """Remove a proposal from storage."""
        self._proposals.pop(proposal_id, None)
        self._states.pop(proposal_id, None)

    async def clear_completed(self) -> int:
        """
        Remove all completed (terminal) proposals.

        Returns:
            Number of proposals removed
        """
        terminal = {
            OrderStatus.FILLED, OrderStatus.CANCELLED,
            OrderStatus.REJECTED, OrderStatus.EXPIRED, OrderStatus.FAILED
        }
        to_remove = [
            pid for pid, p in self._proposals.items()
            if p.status in terminal
        ]
        for pid in to_remove:
            self.remove(pid)
        return len(to_remove)
