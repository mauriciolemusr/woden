"""
Woden Trading Assistant - Position Manager

Manages open positions with stop loss monitoring.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Callable, Awaitable, Protocol, runtime_checkable, TYPE_CHECKING
import logging
from uuid import UUID

from backend.models import (
    Position, StopMonitor, Order, TradeProposal, Quote,
    OrderSide, OrderType, StopType, PositionStatus
)

if TYPE_CHECKING:
    from backend.db.repositories import PositionRepository


logger = logging.getLogger(__name__)


class PositionError(Exception):
    """Base exception for position errors."""
    pass


class PositionNotFoundError(PositionError):
    """Raised when position is not found."""
    pass


class StopTriggerEvent:
    """Event fired when a stop loss or take profit is triggered."""

    def __init__(
        self,
        position_id: str,
        trigger_type: str,  # "stop_loss" or "take_profit"
        trigger_price: Decimal,
        current_price: Decimal,
        quantity: int,
    ):
        self.position_id = position_id
        self.trigger_type = trigger_type
        self.trigger_price = trigger_price
        self.current_price = current_price
        self.quantity = quantity
        self.timestamp = datetime.utcnow()


@runtime_checkable
class QuoteProvider(Protocol):
    """Protocol for getting quotes."""

    async def get_quote(self, symbol: str) -> Optional[Quote]:
        """Get current quote for a symbol."""
        ...


@runtime_checkable
class OrderExecutor(Protocol):
    """Protocol for executing orders."""

    async def execute_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
    ) -> Optional[Order]:
        """Execute a market order."""
        ...


class PositionManager:
    """
    Manages positions and monitors for stop triggers.

    Features:
    - Position tracking with real-time P&L
    - Stop loss monitoring (fixed, percentage, trailing)
    - Take profit targets
    - Automatic exit order placement
    - WebSocket broadcasts for position.update events
    - Database persistence via PositionRepository
    """

    def __init__(
        self,
        quote_provider: Optional[QuoteProvider] = None,
        order_executor: Optional[OrderExecutor] = None,
        on_stop_triggered: Optional[Callable[[StopTriggerEvent], Awaitable[None]]] = None,
        websocket_manager: Optional[Any] = None,
        position_repo: Optional["PositionRepository"] = None,
    ):
        """
        Initialize PositionManager.

        Args:
            quote_provider: Provider for getting current quotes
            order_executor: Executor for placing orders
            on_stop_triggered: Callback when stop is triggered
            websocket_manager: Manager for broadcasting WebSocket events
            position_repo: Repository for database persistence
        """
        # In-memory cache for fast access
        self._positions: dict[str, Position] = {}
        self._quote_provider = quote_provider
        self._order_executor = order_executor
        self._on_stop_triggered = on_stop_triggered
        self._websocket_manager = websocket_manager
        self._position_repo = position_repo
        self._monitor_task: Optional[asyncio.Task] = None
        self._monitor_interval: float = 5.0  # Check every 5 seconds

    def set_position_repo(self, position_repo: "PositionRepository") -> None:
        """Set the position repository for database persistence."""
        self._position_repo = position_repo

    async def _broadcast_position_update(self, position: Position, event_type: str = "update") -> None:
        """Broadcast position.update event via WebSocket."""
        if self._websocket_manager is None:
            return

        try:
            data = {
                "id": position.id,
                "symbol": position.symbol,
                "side": position.side.value if hasattr(position.side, "value") else str(position.side),
                "quantity": position.quantity,
                "entry_price": str(position.entry_price),
                "current_price": str(position.current_price) if position.current_price else None,
                "unrealized_pnl": str(position.unrealized_pnl),
                "realized_pnl": str(position.realized_pnl),
                "status": position.status.value if hasattr(position.status, "value") else str(position.status),
                "event": event_type,
                "timestamp": datetime.utcnow().isoformat(),
            }
            await self._websocket_manager.broadcast(
                {"type": "position.update", "data": data},
                channel="positions",
            )
            logger.debug(f"Broadcast position.update for position {position.id}")
        except Exception as e:
            logger.error(f"Failed to broadcast position.update: {e}")

    async def open_position(
        self,
        proposal_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        entry_price: Decimal,
        stop_loss: Optional[StopMonitor] = None,
        strategy_name: Optional[str] = None,
    ) -> Position:
        """
        Open a new position.

        Args:
            proposal_id: Associated proposal ID
            symbol: Ticker symbol
            side: Long or short
            quantity: Number of shares
            entry_price: Entry price
            stop_loss: Stop monitor configuration
            strategy_name: Strategy that generated this trade

        Returns:
            New Position instance
        """
        position = Position.create(
            proposal_id=proposal_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            entry_price=entry_price,
            stop_monitor=stop_loss,
            strategy_name=strategy_name,
        )

        # Set initial current price
        position = position.update_price(entry_price)

        # Store in memory
        self._positions[position.id] = position

        # Persist to database if repository is available
        if self._position_repo:
            try:
                proposal_uuid = None
                try:
                    proposal_uuid = UUID(proposal_id)
                except (ValueError, AttributeError):
                    pass

                db_position = await self._position_repo.create(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    entry_price=entry_price,
                    proposal_id=proposal_uuid,
                    strategy_name=strategy_name,
                )

                # Add stop monitor if provided
                if stop_loss:
                    await self._position_repo.add_stop_monitor(
                        position_id=db_position.id,
                        stop_type=stop_loss.stop_type,
                        stop_price=stop_loss.stop_price,
                        stop_percentage=stop_loss.stop_percentage,
                        trail_amount=stop_loss.trail_amount,
                        take_profit_1=stop_loss.take_profit_1,
                        take_profit_1_pct=stop_loss.take_profit_1_pct,
                        take_profit_2=stop_loss.take_profit_2,
                        take_profit_2_pct=stop_loss.take_profit_2_pct,
                        take_profit_3=stop_loss.take_profit_3,
                        take_profit_3_pct=stop_loss.take_profit_3_pct,
                    )

                logger.debug(f"Position {position.id} persisted to database")
            except Exception as e:
                logger.error(f"Failed to persist position to database: {e}")

        logger.info(
            f"Opened position {position.id}: {side.value} {quantity} {symbol} @ {entry_price}"
        )

        # Broadcast position.update event
        asyncio.create_task(self._broadcast_position_update(position, "opened"))

        return position

    def open_from_order(
        self,
        order: Order,
        proposal: Optional[TradeProposal] = None,
    ) -> Position:
        """
        Open a position from a filled order.

        Args:
            order: The filled order
            proposal: Original proposal (for stop loss config)

        Returns:
            New Position instance
        """
        if not order.average_fill_price:
            raise PositionError("Order has no fill price")

        # Create stop monitor from proposal if available
        stop_monitor = None
        if proposal and proposal.stop_loss:
            sl = proposal.stop_loss
            stop_monitor = StopMonitor.create(
                position_id="",  # Will be set after position creation
                stop_type=sl.stop_type,
                stop_price=sl.price,
                stop_percentage=sl.percentage,
                trail_amount=sl.trail_amount,
            )

        position = Position.create(
            proposal_id=order.proposal_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.filled_quantity,
            entry_price=order.average_fill_price,
            strategy_name=proposal.rationale.strategy_name if proposal and proposal.rationale else None,
        )

        # Attach stop monitor with correct position ID
        if stop_monitor:
            stop_monitor = StopMonitor.create(
                position_id=position.id,
                stop_type=stop_monitor.stop_type,
                stop_price=stop_monitor.stop_price,
                stop_percentage=stop_monitor.stop_percentage,
                trail_amount=stop_monitor.trail_amount,
            )
            position = position.with_stop_monitor(stop_monitor)

        # Set current price
        position = position.update_price(order.average_fill_price)

        self._positions[position.id] = position

        logger.info(
            f"Opened position {position.id} from order {order.id}: "
            f"{order.side.value} {order.filled_quantity} {order.symbol} @ {order.average_fill_price}"
        )

        # Broadcast position.update event
        asyncio.create_task(self._broadcast_position_update(position, "opened"))

        return position

    def get_position(self, position_id: str) -> Optional[Position]:
        """Get position by ID."""
        return self._positions.get(position_id)

    def get_position_by_symbol(self, symbol: str) -> Optional[Position]:
        """Get open position for a symbol."""
        for pos in self._positions.values():
            if pos.symbol.upper() == symbol.upper() and pos.is_open:
                return pos
        return None

    def get_open_positions(self) -> list[Position]:
        """Get all open positions."""
        return [p for p in self._positions.values() if p.is_open]

    def get_all_positions(self) -> list[Position]:
        """Get all positions."""
        return list(self._positions.values())

    async def get_open_positions_from_db(self) -> list[Position]:
        """Get all open positions from database."""
        if not self._position_repo:
            return self.get_open_positions()

        try:
            db_positions = await self._position_repo.get_open_positions()
            # Return the in-memory positions for now
            # In a full implementation, we'd convert DB models to domain models
            return self.get_open_positions()
        except Exception as e:
            logger.error(f"Failed to get open positions from DB: {e}")
            return self.get_open_positions()

    async def update_prices(self) -> list[Position]:
        """
        Update all position prices from quote provider.

        Returns:
            List of updated positions
        """
        if not self._quote_provider:
            return []

        updated = []
        for position_id, position in list(self._positions.items()):
            if not position.is_open:
                continue

            try:
                quote = await self._quote_provider.get_quote(position.symbol)
                if quote:
                    updated_pos = position.update_price(quote.last_price)
                    self._positions[position_id] = updated_pos
                    updated.append(updated_pos)

                    # Persist price update to database
                    if self._position_repo:
                        try:
                            await self._position_repo.update_price(
                                position_id=UUID(position_id),
                                current_price=quote.last_price,
                                unrealized_pnl=updated_pos.unrealized_pnl,
                                unrealized_pnl_percent=updated_pos.unrealized_pnl_percent,
                            )
                        except Exception as e:
                            logger.error(f"Failed to update price in DB: {e}")

            except Exception as e:
                logger.error(f"Failed to update price for {position.symbol}: {e}")

        return updated

    async def check_stops(self) -> list[StopTriggerEvent]:
        """
        Check all positions for stop triggers.

        Returns:
            List of triggered stop events
        """
        triggers = []

        for position_id, position in list(self._positions.items()):
            if not position.is_open or not position.stop_monitor:
                continue
            if not position.stop_monitor.is_active:
                continue
            if not position.current_price:
                continue

            monitor = position.stop_monitor
            current_price = position.current_price

            # Check stop loss
            if monitor.check_stop(current_price):
                event = StopTriggerEvent(
                    position_id=position_id,
                    trigger_type="stop_loss",
                    trigger_price=monitor.stop_price,
                    current_price=current_price,
                    quantity=position.quantity,
                )
                triggers.append(event)

                # Mark stop as triggered
                triggered_monitor = monitor.trigger("stop_loss_hit")
                position = position.model_copy(update={"stop_monitor": triggered_monitor})
                self._positions[position_id] = position

                # Persist trigger to database
                if self._position_repo:
                    try:
                        await self._position_repo.trigger_stop(
                            position_id=UUID(position_id),
                            reason="stop_loss_hit"
                        )
                    except Exception as e:
                        logger.error(f"Failed to trigger stop in DB: {e}")

                logger.warning(
                    f"Stop loss triggered for {position.symbol}: "
                    f"stop={monitor.stop_price}, current={current_price}"
                )

                # Execute exit order if executor available
                if self._order_executor:
                    await self._execute_exit(position)

            # Check take profit levels
            elif tp_level := monitor.check_take_profit(current_price):
                # Get the quantity to sell at this level
                pct_map = {
                    1: monitor.take_profit_1_pct,
                    2: monitor.take_profit_2_pct,
                    3: monitor.take_profit_3_pct,
                }
                tp_pct = pct_map.get(tp_level)
                if tp_pct:
                    exit_qty = int(position.quantity * (tp_pct / 100))
                    if exit_qty > 0:
                        event = StopTriggerEvent(
                            position_id=position_id,
                            trigger_type=f"take_profit_{tp_level}",
                            trigger_price=getattr(monitor, f"take_profit_{tp_level}"),
                            current_price=current_price,
                            quantity=exit_qty,
                        )
                        triggers.append(event)

                        logger.info(
                            f"Take profit {tp_level} triggered for {position.symbol}: "
                            f"target={event.trigger_price}, current={current_price}"
                        )

        # Notify callbacks
        for event in triggers:
            if self._on_stop_triggered:
                try:
                    await self._on_stop_triggered(event)
                except Exception as e:
                    logger.error(f"Stop trigger callback failed: {e}")

        return triggers

    async def _execute_exit(self, position: Position) -> Optional[Order]:
        """Execute an exit order for a position."""
        if not self._order_executor:
            return None

        # Determine exit side
        exit_side = OrderSide.SELL if position.side == OrderSide.BUY else OrderSide.BUY

        try:
            # Mark position as closing
            position = position.mark_closing()
            self._positions[position.id] = position

            # Persist closing status to database
            if self._position_repo:
                try:
                    await self._position_repo.update_status(
                        position_id=UUID(position.id),
                        status=PositionStatus.CLOSING,
                    )
                except Exception as e:
                    logger.error(f"Failed to update position status in DB: {e}")

            order = await self._order_executor.execute_market_order(
                symbol=position.symbol,
                side=exit_side,
                quantity=position.quantity,
            )

            if order:
                logger.info(f"Exit order placed for position {position.id}: order {order.id}")

            return order

        except Exception as e:
            logger.error(f"Failed to execute exit order: {e}")
            return None

    async def close_position(
        self,
        position_id: str,
        exit_price: Decimal,
        exit_quantity: Optional[int] = None,
    ) -> Position:
        """
        Close or partially close a position.

        Args:
            position_id: The position ID
            exit_price: Exit price
            exit_quantity: Quantity to close (None = full position)

        Returns:
            Updated Position
        """
        position = self._positions.get(position_id)
        if not position:
            raise PositionNotFoundError(f"Position {position_id} not found")

        close_qty = exit_quantity or position.quantity
        updated = position.partial_close(close_qty, exit_price)
        self._positions[position_id] = updated

        # Calculate realized P&L for database update
        if position.side == OrderSide.BUY:
            realized_pnl_delta = (exit_price - position.entry_price) * close_qty
        else:
            realized_pnl_delta = (position.entry_price - exit_price) * close_qty

        # Persist to database
        if self._position_repo:
            try:
                await self._position_repo.partial_close(
                    position_id=UUID(position_id),
                    close_quantity=close_qty,
                    exit_price=exit_price,
                    realized_pnl_delta=realized_pnl_delta,
                )
            except Exception as e:
                logger.error(f"Failed to close position in DB: {e}")

        logger.info(
            f"Closed {close_qty} shares of position {position_id} @ {exit_price}, "
            f"P&L: {updated.realized_pnl}"
        )

        # Broadcast position.update event
        event_type = "closed" if updated.quantity == 0 or not updated.is_open else "partial_close"
        asyncio.create_task(self._broadcast_position_update(updated, event_type))

        return updated

    async def add_stop_monitor(
        self,
        position_id: str,
        stop_type: StopType,
        stop_price: Optional[Decimal] = None,
        stop_percentage: Optional[Decimal] = None,
        trail_amount: Optional[Decimal] = None,
        take_profit_targets: Optional[list[tuple[Decimal, Decimal]]] = None,
    ) -> Position:
        """
        Add or update stop monitor for a position.

        Args:
            position_id: The position ID
            stop_type: Type of stop loss
            stop_price: Fixed stop price
            stop_percentage: Percentage-based stop
            trail_amount: Trail amount for trailing stops
            take_profit_targets: List of (price, percentage) targets

        Returns:
            Updated Position
        """
        position = self._positions.get(position_id)
        if not position:
            raise PositionNotFoundError(f"Position {position_id} not found")

        # Calculate stop price if percentage-based
        if stop_type == StopType.PERCENTAGE and stop_percentage and not stop_price:
            if position.side == OrderSide.BUY:
                stop_price = position.entry_price * (1 - stop_percentage / 100)
            else:
                stop_price = position.entry_price * (1 + stop_percentage / 100)

        monitor = StopMonitor.create(
            position_id=position_id,
            stop_type=stop_type,
            stop_price=stop_price,
            stop_percentage=stop_percentage,
            trail_amount=trail_amount,
        )

        # Add take profit targets
        if take_profit_targets:
            updates = {}
            for i, (price, pct) in enumerate(take_profit_targets[:3], 1):
                updates[f"take_profit_{i}"] = price
                updates[f"take_profit_{i}_pct"] = pct
            if updates:
                monitor = monitor.model_copy(update=updates)

        position = position.with_stop_monitor(monitor)
        self._positions[position_id] = position

        # Persist to database
        if self._position_repo:
            try:
                tp1 = take_profit_targets[0] if take_profit_targets and len(take_profit_targets) > 0 else (None, None)
                tp2 = take_profit_targets[1] if take_profit_targets and len(take_profit_targets) > 1 else (None, None)
                tp3 = take_profit_targets[2] if take_profit_targets and len(take_profit_targets) > 2 else (None, None)

                await self._position_repo.add_stop_monitor(
                    position_id=UUID(position_id),
                    stop_type=stop_type,
                    stop_price=stop_price,
                    stop_percentage=stop_percentage,
                    trail_amount=trail_amount,
                    take_profit_1=tp1[0] if tp1 else None,
                    take_profit_1_pct=tp1[1] if tp1 else None,
                    take_profit_2=tp2[0] if tp2 else None,
                    take_profit_2_pct=tp2[1] if tp2 else None,
                    take_profit_3=tp3[0] if tp3 else None,
                    take_profit_3_pct=tp3[1] if tp3 else None,
                )
            except Exception as e:
                logger.error(f"Failed to add stop monitor in DB: {e}")

        logger.info(f"Added stop monitor to position {position_id}: {stop_type.value}")

        # Broadcast position.update event
        asyncio.create_task(self._broadcast_position_update(position, "stop_updated"))

        return position

    async def update_trailing_stop(
        self,
        position_id: str,
        current_price: Decimal,
    ) -> Position:
        """
        Update trailing stop for a position.

        Args:
            position_id: The position ID
            current_price: Current market price

        Returns:
            Updated Position
        """
        position = self._positions.get(position_id)
        if not position or not position.stop_monitor:
            raise PositionNotFoundError(f"Position {position_id} not found or has no stop monitor")

        updated = position.update_price(current_price)
        self._positions[position_id] = updated

        # If trailing stop was updated, persist to database
        if self._position_repo and updated.stop_monitor:
            try:
                await self._position_repo.update_trailing_stop(
                    position_id=UUID(position_id),
                    stop_price=updated.stop_monitor.stop_price,
                    trailing_high=updated.stop_monitor.trailing_high or current_price,
                )
            except Exception as e:
                logger.error(f"Failed to update trailing stop in DB: {e}")

        return updated

    async def start_monitoring(self, interval: float = 5.0) -> None:
        """
        Start background stop monitoring.

        Args:
            interval: Check interval in seconds
        """
        if self._monitor_task and not self._monitor_task.done():
            return

        self._monitor_interval = interval

        async def monitor_loop():
            while True:
                try:
                    # Update prices
                    await self.update_prices()

                    # Check stops
                    await self.check_stops()

                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.error(f"Monitor loop error: {e}")

                await asyncio.sleep(self._monitor_interval)

        self._monitor_task = asyncio.create_task(monitor_loop())
        logger.info(f"Position monitoring started (interval: {interval}s)")

    async def stop_monitoring(self) -> None:
        """Stop background monitoring."""
        if self._monitor_task and not self._monitor_task.done():
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        self._monitor_task = None
        logger.info("Position monitoring stopped")

    async def get_portfolio_summary(self) -> dict:
        """
        Get portfolio summary statistics.

        Returns:
            Dictionary with portfolio metrics
        """
        # Try to get from database first
        if self._position_repo:
            try:
                return await self._position_repo.get_portfolio_summary()
            except Exception as e:
                logger.error(f"Failed to get portfolio summary from DB: {e}")

        # Fall back to in-memory calculation
        open_positions = self.get_open_positions()

        total_value = Decimal("0")
        total_unrealized_pnl = Decimal("0")
        total_realized_pnl = Decimal("0")

        for pos in open_positions:
            if pos.market_value:
                total_value += pos.market_value
            total_unrealized_pnl += pos.unrealized_pnl

        for pos in self._positions.values():
            total_realized_pnl += pos.realized_pnl

        return {
            "position_count": len(open_positions),
            "total_market_value": total_value,
            "total_unrealized_pnl": total_unrealized_pnl,
            "total_realized_pnl": total_realized_pnl,
            "total_pnl": total_unrealized_pnl + total_realized_pnl,
            "positions": [
                {
                    "id": p.id,
                    "symbol": p.symbol,
                    "side": p.side.value,
                    "quantity": p.quantity,
                    "entry_price": str(p.entry_price),
                    "current_price": str(p.current_price) if p.current_price else None,
                    "unrealized_pnl": str(p.unrealized_pnl),
                    "unrealized_pnl_percent": str(p.unrealized_pnl_percent),
                    "has_stop": p.stop_monitor is not None,
                }
                for p in open_positions
            ],
        }
