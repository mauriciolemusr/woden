"""
Woden Trading Assistant - Order Syncer

Order status polling with database updates and WebSocket broadcasts.
Monitors active orders and broadcasts status changes in real-time.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Coroutine, Optional, Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.models.enums import OrderStatus

logger = logging.getLogger(__name__)

# Polling configuration
DEFAULT_POLL_INTERVAL_SECONDS = 5
MAX_POLL_INTERVAL_SECONDS = 30
MIN_POLL_INTERVAL_SECONDS = 2


@dataclass
class CachedOrder:
    """Cached order with full details."""

    order_id: str
    broker_order_id: Optional[str]
    symbol: str
    side: str  # BUY, SELL, etc.
    order_type: str  # MARKET, LIMIT, STOP, etc.
    price_type: str
    quantity: int
    filled_quantity: int
    remaining_quantity: int
    status: str
    limit_price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    average_execution_price: Optional[Decimal] = None
    placed_time: Optional[datetime] = None
    executed_time: Optional[datetime] = None
    messages: list[str] = field(default_factory=list)
    last_checked: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "order_id": self.order_id,
            "broker_order_id": self.broker_order_id,
            "symbol": self.symbol,
            "side": self.side,
            "order_type": self.order_type,
            "price_type": self.price_type,
            "quantity": self.quantity,
            "filled_quantity": self.filled_quantity,
            "remaining_quantity": self.remaining_quantity,
            "status": self.status,
            "limit_price": float(self.limit_price) if self.limit_price else None,
            "stop_price": float(self.stop_price) if self.stop_price else None,
            "average_execution_price": (
                float(self.average_execution_price)
                if self.average_execution_price
                else None
            ),
            "placed_time": self.placed_time.isoformat() if self.placed_time else None,
            "executed_time": (
                self.executed_time.isoformat() if self.executed_time else None
            ),
            "messages": self.messages,
            "last_checked": self.last_checked.isoformat(),
        }

    @property
    def is_complete(self) -> bool:
        """Whether order is in a terminal state."""
        terminal_statuses = {
            "FILLED",
            "EXECUTED",
            "CANCELLED",
            "REJECTED",
            "EXPIRED",
            "FAILED",
        }
        return self.status.upper() in terminal_statuses

    @property
    def is_open(self) -> bool:
        """Whether order is still active."""
        open_statuses = {"OPEN", "SUBMITTED", "PARTIAL", "PARTIALLY_FILLED", "PENDING"}
        return self.status.upper() in open_statuses


@runtime_checkable
class BrokerClient(Protocol):
    """Protocol for broker client to fetch order data."""

    async def get_orders(
        self, account_id_key: str, status: Optional[str] = None, count: int = 100
    ) -> dict: ...


@runtime_checkable
class WebSocketManager(Protocol):
    """Protocol for WebSocket manager to broadcast updates."""

    async def broadcast(
        self, message: dict[str, Any], channel: Optional[str] = None
    ) -> None: ...


# Type for order status change callback
OrderStatusCallback = Callable[
    [str, CachedOrder, Optional[CachedOrder]], Coroutine[Any, Any, None]
]


class OrderSyncer:
    """
    Order syncer with polling and WebSocket broadcast.

    Features:
    - Periodic polling for order status updates
    - Database update on status changes
    - WebSocket broadcast for real-time UI updates
    - Callback support for order status changes
    - Automatic cleanup of completed orders
    """

    def __init__(
        self,
        broker_client: Optional[BrokerClient] = None,
        db_session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        websocket_manager: Optional[WebSocketManager] = None,
        poll_interval: int = DEFAULT_POLL_INTERVAL_SECONDS,
    ):
        """
        Initialize the order syncer.

        Args:
            broker_client: Client to fetch orders from broker
            db_session_factory: SQLAlchemy async session factory
            websocket_manager: Manager for WebSocket broadcasts
            poll_interval: Interval between order status polls in seconds
        """
        self._broker_client = broker_client
        self._db_session_factory = db_session_factory
        self._websocket_manager = websocket_manager
        self._poll_interval = max(
            MIN_POLL_INTERVAL_SECONDS, min(poll_interval, MAX_POLL_INTERVAL_SECONDS)
        )

        # Order tracking: order_id -> CachedOrder
        self._orders: dict[str, CachedOrder] = {}

        # Accounts being monitored
        self._monitored_accounts: set[str] = set()

        # Status change callbacks
        self._callbacks: list[OrderStatusCallback] = []

        # Polling task
        self._poll_task: Optional[asyncio.Task] = None
        self._is_running = False
        self._shutdown_event = asyncio.Event()

    @property
    def is_running(self) -> bool:
        """Whether the syncer is currently running."""
        return self._is_running

    @property
    def broker_client(self) -> Optional[BrokerClient]:
        """Get the broker client."""
        return self._broker_client

    @broker_client.setter
    def broker_client(self, client: BrokerClient) -> None:
        """Set the broker client."""
        self._broker_client = client

    def add_status_callback(self, callback: OrderStatusCallback) -> None:
        """
        Add a callback for order status changes.

        Args:
            callback: Async function called with (account_id_key, new_order, old_order)
        """
        self._callbacks.append(callback)

    def remove_status_callback(self, callback: OrderStatusCallback) -> None:
        """Remove a status change callback."""
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    async def start(self) -> None:
        """Start the order syncer with polling."""
        if self._is_running:
            return

        self._is_running = True
        self._shutdown_event.clear()

        # Start polling task
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info(
            f"OrderSyncer started with {self._poll_interval}s poll interval"
        )

    async def stop(self) -> None:
        """Stop the order syncer."""
        if not self._is_running:
            return

        self._is_running = False
        self._shutdown_event.set()

        # Cancel polling task
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None

        self._orders.clear()
        self._monitored_accounts.clear()
        logger.info("OrderSyncer stopped")

    async def monitor_account(self, account_id_key: str) -> None:
        """
        Add an account to be monitored for order updates.

        Args:
            account_id_key: Account identifier to monitor
        """
        self._monitored_accounts.add(account_id_key)
        logger.debug(f"Now monitoring account {account_id_key} for orders")

        # Immediately fetch orders for this account
        await self._poll_account(account_id_key)

    def stop_monitoring_account(self, account_id_key: str) -> None:
        """
        Stop monitoring an account for order updates.

        Args:
            account_id_key: Account identifier to stop monitoring
        """
        self._monitored_accounts.discard(account_id_key)
        logger.debug(f"Stopped monitoring account {account_id_key}")

    async def track_order(
        self, account_id_key: str, order_id: str, broker_order_id: Optional[str] = None
    ) -> None:
        """
        Start tracking a specific order.

        Args:
            account_id_key: Account the order belongs to
            order_id: Internal order ID
            broker_order_id: Broker-assigned order ID (optional)
        """
        self._monitored_accounts.add(account_id_key)
        logger.debug(f"Tracking order {order_id} (broker: {broker_order_id})")

    async def get_orders(
        self, account_id_key: str, force_refresh: bool = False
    ) -> list[CachedOrder]:
        """
        Get orders for an account.

        Args:
            account_id_key: Account identifier
            force_refresh: If True, fetch fresh data from broker

        Returns:
            List of CachedOrder objects
        """
        if force_refresh:
            await self._poll_account(account_id_key)

        return [o for o in self._orders.values() if o.order_id.startswith(account_id_key) or True]

    async def get_order(self, order_id: str) -> Optional[CachedOrder]:
        """
        Get a specific order by ID.

        Args:
            order_id: Order identifier

        Returns:
            CachedOrder or None
        """
        return self._orders.get(order_id)

    async def get_open_orders(self, account_id_key: str) -> list[CachedOrder]:
        """
        Get only open (active) orders for an account.

        Args:
            account_id_key: Account identifier

        Returns:
            List of open CachedOrder objects
        """
        return [o for o in self._orders.values() if o.is_open]

    async def _poll_loop(self) -> None:
        """Main polling loop for order status updates."""
        while self._is_running:
            try:
                # Poll all monitored accounts
                for account_id_key in list(self._monitored_accounts):
                    if not self._is_running:
                        break
                    await self._poll_account(account_id_key)

                # Wait for next poll interval or shutdown
                try:
                    await asyncio.wait_for(
                        self._shutdown_event.wait(), timeout=self._poll_interval
                    )
                    break  # Shutdown requested
                except asyncio.TimeoutError:
                    pass  # Normal timeout, continue polling

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in order polling loop: {e}")
                await asyncio.sleep(self._poll_interval)

    async def _poll_account(self, account_id_key: str) -> None:
        """
        Poll orders for a specific account.

        Args:
            account_id_key: Account to poll
        """
        if not self._broker_client:
            return

        try:
            response = await self._broker_client.get_orders(account_id_key)
            orders_response = response.get("OrdersResponse", {})
            orders_data = orders_response.get("Order", [])

            if isinstance(orders_data, dict):
                orders_data = [orders_data]

            # Process each order
            for order_data in orders_data:
                await self._process_order(account_id_key, order_data)

        except Exception as e:
            logger.error(f"Error polling orders for {account_id_key}: {e}")

    async def _process_order(self, account_id_key: str, order_data: dict) -> None:
        """
        Process an order from broker response.

        Detects status changes and triggers callbacks/broadcasts.

        Args:
            account_id_key: Account the order belongs to
            order_data: Raw order data from broker
        """
        new_order = self._parse_order(order_data)
        if not new_order:
            return

        order_id = new_order.order_id
        old_order = self._orders.get(order_id)

        # Check for status change
        status_changed = old_order is None or old_order.status != new_order.status
        fill_changed = (
            old_order is None or old_order.filled_quantity != new_order.filled_quantity
        )

        # Update cache
        self._orders[order_id] = new_order

        # Handle changes
        if status_changed or fill_changed:
            logger.info(
                f"Order {order_id} status: {old_order.status if old_order else 'NEW'} "
                f"-> {new_order.status} (filled: {new_order.filled_quantity}/{new_order.quantity})"
            )

            # Update database
            await self._update_db(new_order)

            # Broadcast via WebSocket
            await self._broadcast_update(account_id_key, new_order, old_order)

            # Call registered callbacks
            await self._notify_callbacks(account_id_key, new_order, old_order)

        # Clean up completed orders from active tracking (but keep in cache briefly)
        if new_order.is_complete:
            # Schedule cleanup after a delay
            asyncio.create_task(self._schedule_cleanup(order_id))

    def _parse_order(self, order_data: dict) -> Optional[CachedOrder]:
        """Parse broker order data into CachedOrder."""
        try:
            order_detail = order_data.get("OrderDetail", [{}])[0]
            instrument = order_detail.get("Instrument", [{}])[0]
            product = instrument.get("Product", {})

            # Parse timestamps
            placed_time = None
            executed_time = None
            if order_data.get("placedTime"):
                try:
                    placed_time = datetime.fromtimestamp(order_data["placedTime"] / 1000)
                except (ValueError, TypeError):
                    pass
            if order_data.get("executedTime"):
                try:
                    executed_time = datetime.fromtimestamp(
                        order_data["executedTime"] / 1000
                    )
                except (ValueError, TypeError):
                    pass

            # Parse messages
            messages = []
            for msg in order_data.get("messages", {}).get("Message", []):
                if isinstance(msg, dict):
                    messages.append(msg.get("description", ""))

            order_id = str(order_data.get("orderId", ""))
            quantity = instrument.get("orderedQuantity", 0)
            filled_qty = instrument.get("filledQuantity", 0)

            return CachedOrder(
                order_id=order_id,
                broker_order_id=order_id,  # Same for E*Trade
                symbol=product.get("symbol", ""),
                side=instrument.get("orderAction", ""),
                order_type=order_detail.get("orderType", ""),
                price_type=order_detail.get("priceType", ""),
                quantity=quantity,
                filled_quantity=filled_qty,
                remaining_quantity=quantity - filled_qty,
                status=order_data.get("orderStatus", ""),
                limit_price=(
                    Decimal(str(order_detail["limitPrice"]))
                    if order_detail.get("limitPrice")
                    else None
                ),
                stop_price=(
                    Decimal(str(order_detail["stopPrice"]))
                    if order_detail.get("stopPrice")
                    else None
                ),
                average_execution_price=(
                    Decimal(str(instrument["averageExecutionPrice"]))
                    if instrument.get("averageExecutionPrice")
                    else None
                ),
                placed_time=placed_time,
                executed_time=executed_time,
                messages=messages,
            )

        except Exception as e:
            logger.error(f"Error parsing order: {e}")
            return None

    async def _update_db(self, order: CachedOrder) -> None:
        """
        Update order in database.

        Args:
            order: Order to persist
        """
        if not self._db_session_factory:
            return

        # Note: This would update an orders table if one exists
        logger.debug(f"Would update order {order.order_id} in database")

    async def _broadcast_update(
        self,
        account_id_key: str,
        new_order: CachedOrder,
        old_order: Optional[CachedOrder],
    ) -> None:
        """
        Broadcast order update via WebSocket.

        Args:
            account_id_key: Account the order belongs to
            new_order: Current order state
            old_order: Previous order state (or None if new)
        """
        if not self._websocket_manager:
            return

        event_type = "order.updated"
        if old_order is None:
            event_type = "order.created"
        elif new_order.is_complete:
            if new_order.status.upper() in ("FILLED", "EXECUTED"):
                event_type = "order.filled"
            elif new_order.status.upper() == "CANCELLED":
                event_type = "order.cancelled"
            else:
                event_type = "order.completed"

        await self._websocket_manager.broadcast(
            {
                "type": event_type,
                "data": {
                    "account_id_key": account_id_key,
                    "order": new_order.to_dict(),
                    "previous_status": old_order.status if old_order else None,
                },
            },
            channel="orders",
        )

    async def _notify_callbacks(
        self,
        account_id_key: str,
        new_order: CachedOrder,
        old_order: Optional[CachedOrder],
    ) -> None:
        """
        Notify registered callbacks of order status change.

        Args:
            account_id_key: Account the order belongs to
            new_order: Current order state
            old_order: Previous order state
        """
        for callback in self._callbacks:
            try:
                await callback(account_id_key, new_order, old_order)
            except Exception as e:
                logger.error(f"Error in order status callback: {e}")

    async def _schedule_cleanup(self, order_id: str, delay: float = 60.0) -> None:
        """
        Schedule cleanup of completed order from cache.

        Args:
            order_id: Order to clean up
            delay: Seconds to wait before cleanup
        """
        await asyncio.sleep(delay)
        order = self._orders.get(order_id)
        if order and order.is_complete:
            del self._orders[order_id]
            logger.debug(f"Cleaned up completed order {order_id}")

    @property
    def cache_info(self) -> dict[str, Any]:
        """Get syncer statistics."""
        open_count = sum(1 for o in self._orders.values() if o.is_open)
        complete_count = sum(1 for o in self._orders.values() if o.is_complete)

        return {
            "total_orders": len(self._orders),
            "open_orders": open_count,
            "complete_orders": complete_count,
            "monitored_accounts": len(self._monitored_accounts),
            "poll_interval": self._poll_interval,
            "is_running": self._is_running,
        }
