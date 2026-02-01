"""
Woden Trading Assistant - Order Execution

Handles order execution flow from confirmed proposal to broker submission.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional, Protocol, runtime_checkable
import logging

from backend.models import (
    TradeProposal, Order, OrderFill, OrderPreview, TradeEntry,
    OrderSide, OrderType, OrderStatus, OrderDuration, TradingMode
)
from backend.trading.state_machine import OrderStateMachine, OrderState, StateTransitionError


logger = logging.getLogger(__name__)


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
    ):
        self._broker = broker
        self._account_id = account_id
        self._trading_mode = trading_mode
        self._orders: dict[str, Order] = {}
        self._states: dict[str, OrderState] = {}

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
