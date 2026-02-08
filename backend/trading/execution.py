"""
Woden Trading Assistant - Order Execution

Handles order execution flow from confirmed proposal to broker submission.
"""
import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Awaitable, Optional, Protocol, runtime_checkable
import logging

from backend.models import (
    TradeProposal, Order, OrderFill, OrderPreview, TradeEntry,
    OrderSide, OrderType, OrderStatus, OrderDuration, TradingMode
)
from backend.trading.state_machine import OrderStateMachine, OrderState, StateTransitionError


logger = logging.getLogger(__name__)

# Type alias for the WebSocket broadcast callback
BroadcastFn = Callable[[str, dict[str, Any]], Awaitable[None]]


class ExecutionError(Exception):
    """Base exception for execution errors."""
    pass


class OrderSubmissionError(ExecutionError):
    """Raised when order submission fails."""
    pass


class OrderPreviewError(ExecutionError):
    """Raised when order preview fails."""
    pass


class InsufficientFundsError(ExecutionError):
    """Raised when there are insufficient funds for the order."""
    pass


@dataclass
class ExecutionResult:
    """Result of an order execution attempt."""
    success: bool
    order: Optional[Order] = None
    trade_entry: Optional[TradeEntry] = None
    error_message: Optional[str] = None
    broker_order_id: Optional[str] = None
    confirmation_source: Optional[str] = None  # 'ui' | 'whatsapp'
    confirmed_at: Optional[datetime] = None
    proposal_context: Optional[dict] = None
    slippage_cents: Optional[Decimal] = None


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker operations."""

    async def preview_order(
        self,
        account_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        limit_price: Optional[Decimal] = None,
        stop_price: Optional[Decimal] = None,
    ) -> OrderPreview:
        """Get order preview from broker."""
        ...

    async def place_order(
        self,
        account_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        limit_price: Optional[Decimal] = None,
        stop_price: Optional[Decimal] = None,
        duration: OrderDuration = OrderDuration.DAY,
    ) -> str:  # Returns broker order ID
        """Place order with broker."""
        ...

    async def get_order_status(
        self,
        account_id: str,
        order_id: str,
    ) -> OrderStatus:
        """Get current order status from broker."""
        ...

    async def cancel_order(
        self,
        account_id: str,
        order_id: str,
    ) -> bool:
        """Cancel an order."""
        ...


class PaperBroker:
    """
    Paper trading broker for simulation.

    Simulates order execution without real broker interaction.
    """

    def __init__(self):
        self._order_counter = 0
        self._orders: dict[str, dict] = {}

    async def preview_order(
        self,
        account_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        limit_price: Optional[Decimal] = None,
        stop_price: Optional[Decimal] = None,
    ) -> OrderPreview:
        """Simulate order preview."""
        # Use limit price or a dummy price for market orders
        price = limit_price or Decimal("100.00")
        total_cost = price * quantity
        commission = Decimal("0.00")  # Commission-free trading

        return OrderPreview(
            estimated_total_cost=total_cost + commission,
            estimated_commission=commission,
            estimated_price=price,
            buying_power_required=total_cost,
        )

    async def place_order(
        self,
        account_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        limit_price: Optional[Decimal] = None,
        stop_price: Optional[Decimal] = None,
        duration: OrderDuration = OrderDuration.DAY,
    ) -> str:
        """Simulate order placement."""
        self._order_counter += 1
        order_id = f"PAPER_{self._order_counter:08d}"

        self._orders[order_id] = {
            "account_id": account_id,
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "quantity": quantity,
            "limit_price": limit_price,
            "stop_price": stop_price,
            "duration": duration,
            "status": OrderStatus.OPEN if order_type == OrderType.LIMIT else OrderStatus.FILLED,
            "created_at": datetime.utcnow(),
        }

        # Simulate immediate fill for market orders
        if order_type == OrderType.MARKET:
            self._orders[order_id]["status"] = OrderStatus.FILLED
            self._orders[order_id]["filled_at"] = datetime.utcnow()
            self._orders[order_id]["fill_price"] = limit_price or Decimal("100.00")

        return order_id

    async def get_order_status(
        self,
        account_id: str,
        order_id: str,
    ) -> OrderStatus:
        """Get simulated order status."""
        order = self._orders.get(order_id)
        if not order:
            raise ExecutionError(f"Order {order_id} not found")
        return order["status"]

    async def cancel_order(
        self,
        account_id: str,
        order_id: str,
    ) -> bool:
        """Cancel a simulated order."""
        order = self._orders.get(order_id)
        if not order:
            return False
        if order["status"] in (OrderStatus.FILLED, OrderStatus.CANCELLED):
            return False
        order["status"] = OrderStatus.CANCELLED
        return True


class ExecutionEngine:
    """
    Orchestrates order execution from proposal to completion.

    Handles:
    - Order preview and validation
    - Order submission
    - Status tracking
    - Fill processing
    """

    def __init__(
        self,
        broker: BrokerClient,
        account_id: str,
        trading_mode: TradingMode = TradingMode.PAPER,
        broadcast: BroadcastFn | None = None,
    ):
        self._broker = broker
        self._account_id = account_id
        self._trading_mode = trading_mode
        self._orders: dict[str, Order] = {}
        self._states: dict[str, OrderState] = {}
        self._broadcast = broadcast

    @property
    def trading_mode(self) -> TradingMode:
        """Current trading mode."""
        return self._trading_mode

    async def preview(self, proposal: TradeProposal) -> OrderPreview:
        """
        Get order preview from broker.

        Args:
            proposal: The trade proposal to preview

        Returns:
            OrderPreview with costs and requirements

        Raises:
            OrderPreviewError: If preview fails
        """
        try:
            preview = await self._broker.preview_order(
                account_id=self._account_id,
                symbol=proposal.symbol,
                side=proposal.side,
                order_type=proposal.order_type,
                quantity=proposal.quantity,
                limit_price=proposal.limit_price,
                stop_price=proposal.stop_price,
            )
            return preview
        except Exception as e:
            logger.error(f"Order preview failed: {e}")
            raise OrderPreviewError(f"Failed to preview order: {e}")

    async def execute(
        self,
        proposal: TradeProposal,
        skip_preview: bool = False,
    ) -> ExecutionResult:
        """
        Execute a confirmed trade proposal.

        Args:
            proposal: The confirmed trade proposal
            skip_preview: Skip preview step (for paper trading)

        Returns:
            ExecutionResult with order and status

        Raises:
            ExecutionError: If execution fails
        """
        if proposal.status != OrderStatus.CONFIRMED:
            return ExecutionResult(
                success=False,
                error_message=f"Proposal must be CONFIRMED, got {proposal.status.value}"
            )

        # Preview order (unless skipped)
        if not skip_preview:
            try:
                preview = await self.preview(proposal)
                if preview.has_warnings:
                    logger.warning(f"Order warnings: {preview.warnings}")
            except OrderPreviewError as e:
                return ExecutionResult(success=False, error_message=str(e))

        # Create internal order record
        order = Order.from_proposal(
            proposal_id=proposal.id,
            symbol=proposal.symbol,
            side=proposal.side,
            order_type=proposal.order_type,
            quantity=proposal.quantity,
            limit_price=proposal.limit_price,
            stop_price=proposal.stop_price,
        )

        # Create state machine
        state = OrderStateMachine.create(order.id)

        # Store order
        self._orders[order.id] = order
        self._states[order.id] = state

        # Submit to broker
        try:
            broker_order_id = await self._broker.place_order(
                account_id=self._account_id,
                symbol=proposal.symbol,
                side=proposal.side,
                order_type=proposal.order_type,
                quantity=proposal.quantity,
                limit_price=proposal.limit_price,
                stop_price=proposal.stop_price,
            )

            # Update order with broker ID
            order = order.with_broker_id(broker_order_id)
            self._orders[order.id] = order

            # Transition state to SUBMITTED then OPEN
            state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
            state = state.transition_to(OrderStatus.CONFIRMED)
            state = state.transition_to(OrderStatus.SUBMITTED, metadata={"broker_order_id": broker_order_id})
            state = state.transition_to(OrderStatus.OPEN)
            self._states[order.id] = state

            logger.info(f"Order {order.id} submitted, broker ID: {broker_order_id}")

            return ExecutionResult(
                success=True,
                order=order,
                broker_order_id=broker_order_id,
            )

        except Exception as e:
            logger.error(f"Order submission failed: {e}")

            # Update order status to FAILED
            order = order.with_status(OrderStatus.FAILED, error_message=str(e))
            self._orders[order.id] = order

            try:
                state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
                state = state.transition_to(OrderStatus.CONFIRMED)
                state = state.transition_to(OrderStatus.SUBMITTED)
                state = state.transition_to(OrderStatus.FAILED, reason=str(e))
                self._states[order.id] = state
            except StateTransitionError:
                pass

            return ExecutionResult(
                success=False,
                order=order,
                error_message=str(e),
            )

    async def process_fill(
        self,
        order_id: str,
        fill_quantity: int,
        fill_price: Decimal,
        commission: Decimal = Decimal("0"),
    ) -> Order:
        """
        Process an order fill.

        Args:
            order_id: The order ID
            fill_quantity: Number of shares filled
            fill_price: Fill price
            commission: Commission charged

        Returns:
            Updated Order
        """
        order = self._orders.get(order_id)
        if not order:
            raise ExecutionError(f"Order {order_id} not found")

        # Create fill record
        fill = OrderFill.create(
            order_id=order_id,
            quantity=fill_quantity,
            price=fill_price,
            commission=commission,
        )

        # Add fill to order
        order = order.with_fill(fill)
        self._orders[order_id] = order

        # Update state machine
        state = self._states.get(order_id)
        if state and state.is_active():
            try:
                if order.status == OrderStatus.FILLED:
                    state = state.transition_to(OrderStatus.FILLED)
                elif order.status == OrderStatus.PARTIALLY_FILLED:
                    state = state.transition_to(OrderStatus.PARTIALLY_FILLED)
                self._states[order_id] = state
            except StateTransitionError:
                pass

        logger.info(
            f"Order {order_id} fill: {fill_quantity}@{fill_price}, "
            f"filled {order.filled_quantity}/{order.quantity}"
        )

        return order

    async def cancel(self, order_id: str) -> bool:
        """
        Cancel an order.

        Args:
            order_id: The order ID

        Returns:
            True if cancellation was successful
        """
        order = self._orders.get(order_id)
        if not order:
            raise ExecutionError(f"Order {order_id} not found")

        if not order.broker_order_id:
            # Not yet submitted to broker
            order = order.with_status(OrderStatus.CANCELLED)
            self._orders[order_id] = order
            return True

        # Cancel with broker
        try:
            success = await self._broker.cancel_order(
                account_id=self._account_id,
                order_id=order.broker_order_id,
            )

            if success:
                order = order.with_status(OrderStatus.CANCELLED)
                self._orders[order_id] = order

                state = self._states.get(order_id)
                if state:
                    try:
                        state = state.transition_to(OrderStatus.CANCELLED)
                        self._states[order_id] = state
                    except StateTransitionError:
                        pass

                logger.info(f"Order {order_id} cancelled")

            return success

        except Exception as e:
            logger.error(f"Order cancellation failed: {e}")
            return False

    async def sync_status(self, order_id: str) -> Order:
        """
        Sync order status with broker.

        Args:
            order_id: The order ID

        Returns:
            Updated Order
        """
        order = self._orders.get(order_id)
        if not order or not order.broker_order_id:
            raise ExecutionError(f"Order {order_id} not found or not submitted")

        broker_status = await self._broker.get_order_status(
            account_id=self._account_id,
            order_id=order.broker_order_id,
        )

        if broker_status != order.status:
            order = order.with_status(broker_status)
            self._orders[order_id] = order

            state = self._states.get(order_id)
            if state and state.can_transition_to(broker_status):
                state = state.transition_to(broker_status)
                self._states[order_id] = state

            logger.info(f"Order {order_id} status synced: {broker_status.value}")

        return order

    def get_order(self, order_id: str) -> Optional[Order]:
        """Get an order by ID."""
        return self._orders.get(order_id)

    def get_open_orders(self) -> list[Order]:
        """Get all open orders."""
        return [o for o in self._orders.values() if o.is_open]

    def get_pending_orders(self) -> list[Order]:
        """Get all non-terminal orders."""
        return [o for o in self._orders.values() if not o.is_complete]

    def create_trade_entry(self, order: Order) -> Optional[TradeEntry]:
        """
        Create a trade entry from a filled order.

        Args:
            order: The filled order

        Returns:
            TradeEntry or None if order not filled
        """
        if order.status != OrderStatus.FILLED or not order.average_fill_price:
            return None

        return TradeEntry(
            proposal_id=order.proposal_id,
            symbol=order.symbol,
            side=order.side,
            entry_quantity=order.filled_quantity,
            entry_price=order.average_fill_price,
            entry_time=order.filled_at or datetime.utcnow(),
            entry_commission=sum(f.commission for f in order.fills),
        )

    async def execute_and_log(
        self,
        proposal: TradeProposal,
        confirmation_source: str = "ui",
        skip_preview: bool = False,
    ) -> ExecutionResult:
        """
        Execute a trade and produce a fully-logged ExecutionResult.

        Wraps execute() with:
        - confirmation metadata (source, timestamp)
        - proposal context snapshot (full reasoning, market state)
        - slippage calculation
        - post-trade WebSocket broadcast to conversation feed

        Args:
            proposal: Confirmed trade proposal
            confirmation_source: 'ui' or 'whatsapp'
            skip_preview: Skip the preview step

        Returns:
            ExecutionResult enriched with logging fields
        """
        confirmed_at = datetime.now(timezone.utc)

        # Snapshot the proposal context before execution
        proposal_context = _build_proposal_context(proposal)

        result = await self.execute(proposal, skip_preview=skip_preview)

        # Enrich result with confirmation metadata
        result.confirmation_source = confirmation_source
        result.confirmed_at = confirmed_at
        result.proposal_context = proposal_context

        # Calculate slippage if we have a fill and a proposed price
        if result.success and result.order:
            fill_price = result.order.average_fill_price
            proposed_price = proposal.entry_price_at_proposal or proposal.limit_price
            if fill_price and proposed_price:
                result.slippage_cents = (fill_price - proposed_price) * 100

        # Broadcast post-trade summary to conversation feed
        if self._broadcast:
            try:
                await self._broadcast_trade_summary(result, proposal)
            except Exception as e:
                logger.warning(f"Failed to broadcast trade summary: {e}")

        return result

    async def _broadcast_trade_summary(
        self,
        result: ExecutionResult,
        proposal: TradeProposal,
    ) -> None:
        """Send a post-trade summary event via WebSocket."""
        if not self._broadcast:
            return

        if result.success and result.order:
            side_str = proposal.side.value.upper()
            fill_price = result.order.average_fill_price or Decimal("0")
            slippage_str = ""
            if result.slippage_cents is not None:
                direction = "+" if result.slippage_cents > 0 else ""
                slippage_str = f" | slippage: {direction}{result.slippage_cents:.0f}c"

            summary = (
                f"Trade executed: {side_str} {proposal.quantity} {proposal.symbol} "
                f"@ ${fill_price:.2f}{slippage_str} "
                f"[{result.confirmation_source}]"
            )
            payload = {
                "summary": summary,
                "symbol": proposal.symbol,
                "side": proposal.side.value,
                "quantity": proposal.quantity,
                "fill_price": str(fill_price),
                "slippage_cents": str(result.slippage_cents) if result.slippage_cents else None,
                "confirmation_source": result.confirmation_source,
                "broker_order_id": result.broker_order_id,
                "trading_mode": self._trading_mode.value,
            }
        else:
            summary = (
                f"Trade failed: {proposal.side.value.upper()} {proposal.quantity} "
                f"{proposal.symbol} — {result.error_message}"
            )
            payload = {
                "summary": summary,
                "symbol": proposal.symbol,
                "error": result.error_message,
            }

        await self._broadcast("trade_executed", payload)


def _build_proposal_context(proposal: TradeProposal) -> dict[str, Any]:
    """
    Snapshot the full proposal as a JSONB-safe dict.

    Captures reasoning, confidence, market state at proposal time —
    everything needed to review the decision later.
    """
    ctx: dict[str, Any] = {
        "proposal_id": proposal.id,
        "symbol": proposal.symbol,
        "side": proposal.side.value,
        "order_type": proposal.order_type.value,
        "quantity": proposal.quantity,
        "limit_price": str(proposal.limit_price) if proposal.limit_price else None,
        "stop_price": str(proposal.stop_price) if proposal.stop_price else None,
        "entry_price_at_proposal": str(proposal.entry_price_at_proposal) if proposal.entry_price_at_proposal else None,
        "trigger_type": proposal.trigger_type.value,
        "created_at": proposal.created_at.isoformat() if proposal.created_at else None,
    }

    if proposal.rationale:
        ctx["rationale"] = {
            "thesis": proposal.rationale.thesis,
            "catalysts": proposal.rationale.catalysts,
            "risks": proposal.rationale.risks,
            "confidence": str(proposal.rationale.confidence),
            "strategy_name": proposal.rationale.strategy_name,
        }

    if proposal.stop_loss:
        ctx["stop_loss"] = {
            "stop_type": proposal.stop_loss.stop_type.value,
            "price": str(proposal.stop_loss.price) if proposal.stop_loss.price else None,
        }

    if proposal.take_profit:
        ctx["take_profit"] = {
            "take_profit_type": proposal.take_profit.take_profit_type.value,
            "targets": [
                {"price": str(t.price), "percentage": str(t.percentage)}
                for t in proposal.take_profit.targets
            ],
        }

    return ctx
