"""
Woden Trading Assistant - E*Trade Order Operations

High-level order operations including preview, place, and status tracking.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from backend.broker.client import ETradeClient, ETradeAPIError
from backend.models.enums import OrderSide, OrderType, OrderDuration, OrderStatus

logger = logging.getLogger(__name__)


class ETradeOrderType(str, Enum):
    """E*Trade order types."""
    EQ = "EQ"  # Equity
    OPTN = "OPTN"  # Option
    SPREADS = "SPREADS"  # Option spreads
    BUY_WRITES = "BUY_WRITES"  # Buy writes
    BUTTERFLY = "BUTTERFLY"  # Butterfly spread
    IRON_BUTTERFLY = "IRON_BUTTERFLY"  # Iron butterfly
    CONDOR = "CONDOR"  # Condor spread
    IRON_CONDOR = "IRON_CONDOR"  # Iron condor
    MF = "MF"  # Mutual fund
    MMF = "MMF"  # Money market fund


class ETradeSecurityType(str, Enum):
    """E*Trade security types."""
    EQ = "EQ"  # Equity
    OPTN = "OPTN"  # Option
    MF = "MF"  # Mutual fund
    MMF = "MMF"  # Money market fund


class ETradeMarketSession(str, Enum):
    """E*Trade market sessions."""
    REGULAR = "REGULAR"
    EXTENDED = "EXTENDED"


@dataclass
class OrderPreview:
    """Order preview response."""
    preview_id: str
    preview_time: datetime
    order_type: str
    symbol: str
    quantity: int
    order_action: str
    price_type: str
    limit_price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    estimated_commission: Decimal = Decimal("0")
    estimated_total_amount: Decimal = Decimal("0")
    message: str = ""
    client_order_id: str = ""  # Must reuse between preview and place


@dataclass
class OrderResponse:
    """Order placement response."""
    order_id: str
    placed_time: datetime
    status: str
    symbol: str
    quantity: int
    order_action: str
    price_type: str
    limit_price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    message: str = ""


@dataclass
class OrderDetail:
    """Order detail information."""
    order_id: str
    order_type: str
    status: str
    symbol: str
    quantity: int
    filled_quantity: int
    order_action: str
    price_type: str
    limit_price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    average_execution_price: Optional[Decimal] = None
    placed_time: Optional[datetime] = None
    executed_time: Optional[datetime] = None
    messages: list[str] = field(default_factory=list)


@dataclass
class OrderRequest:
    """Order request structure."""
    symbol: str
    quantity: int
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    duration: OrderDuration = OrderDuration.DAY
    limit_price: Optional[Decimal] = None
    stop_price: Optional[Decimal] = None
    market_session: ETradeMarketSession = ETradeMarketSession.REGULAR
    all_or_none: bool = False
    # Option fields
    security_type: str = "EQ"  # "EQ" or "OPTN"
    call_put: Optional[str] = None  # "CALL" or "PUT"
    expiry_year: Optional[int] = None
    expiry_month: Optional[int] = None
    expiry_day: Optional[int] = None
    strike_price: Optional[float] = None

    def validate(self) -> list[str]:
        """Validate order request."""
        errors = []

        if not self.symbol:
            errors.append("Symbol is required")

        if self.quantity <= 0:
            errors.append("Quantity must be positive")

        if self.order_type in (OrderType.LIMIT, OrderType.STOP_LIMIT) and not self.limit_price:
            errors.append(f"Limit price required for {self.order_type.value} orders")

        if self.order_type in (OrderType.STOP, OrderType.STOP_LIMIT) and not self.stop_price:
            errors.append(f"Stop price required for {self.order_type.value} orders")

        if self.security_type == "OPTN":
            if self.call_put not in ("CALL", "PUT"):
                errors.append("call_put must be CALL or PUT for option orders")
            if not all([self.expiry_year, self.expiry_month, self.expiry_day]):
                errors.append("expiry_year, expiry_month, expiry_day required for option orders")
            if self.strike_price is None:
                errors.append("strike_price required for option orders")

        return errors


class OrderOperations:
    """
    High-level order operations.

    Provides:
    - Order preview before execution
    - Order placement with validation
    - Order status tracking
    - Order cancellation
    """

    def __init__(self, client: ETradeClient):
        """
        Initialize order operations.

        Args:
            client: Authenticated E*Trade client
        """
        self.client = client

    def _map_side_to_etrade(self, side: OrderSide) -> str:
        """Map internal OrderSide to E*Trade order action."""
        mapping = {
            OrderSide.BUY: "BUY",
            OrderSide.SELL: "SELL",
            OrderSide.BUY_TO_COVER: "BUY_TO_COVER",
            OrderSide.SELL_SHORT: "SELL_SHORT",
            OrderSide.BUY_OPEN: "BUY_OPEN",
            OrderSide.SELL_CLOSE: "SELL_CLOSE",
            OrderSide.BUY_CLOSE: "BUY_CLOSE",
            OrderSide.SELL_OPEN: "SELL_OPEN",
        }
        return mapping.get(side, "BUY")

    def _map_order_type_to_etrade(self, order_type: OrderType) -> str:
        """Map internal OrderType to E*Trade price type."""
        mapping = {
            OrderType.MARKET: "MARKET",
            OrderType.LIMIT: "LIMIT",
            OrderType.STOP: "STOP",
            OrderType.STOP_LIMIT: "STOP_LIMIT",
            OrderType.TRAILING_STOP: "TRAILING_STOP_CNST",
        }
        return mapping.get(order_type, "MARKET")

    def _map_duration_to_etrade(self, duration: OrderDuration) -> str:
        """Map internal OrderDuration to E*Trade order term."""
        mapping = {
            OrderDuration.DAY: "GOOD_FOR_DAY",
            OrderDuration.GTC: "GOOD_UNTIL_CANCEL",
            OrderDuration.IOC: "IMMEDIATE_OR_CANCEL",
            OrderDuration.FOK: "FILL_OR_KILL",
        }
        return mapping.get(duration, "GOOD_FOR_DAY")

    def _map_etrade_status(self, status: str) -> OrderStatus:
        """Map E*Trade order status to internal OrderStatus."""
        mapping = {
            "OPEN": OrderStatus.OPEN,
            "EXECUTED": OrderStatus.FILLED,
            "PARTIAL": OrderStatus.PARTIALLY_FILLED,
            "CANCELLED": OrderStatus.CANCELLED,
            "CANCEL_REQUESTED": OrderStatus.OPEN,
            "EXPIRED": OrderStatus.EXPIRED,
            "REJECTED": OrderStatus.REJECTED,
            "PENDING": OrderStatus.SUBMITTED,
            "QUEUED": OrderStatus.SUBMITTED,
        }
        return mapping.get(status.upper(), OrderStatus.SUBMITTED)

    def _build_order_request(
        self,
        order: OrderRequest,
        preview_id: Optional[str] = None,
        client_order_id: Optional[str] = None,
    ) -> dict:
        """Build E*Trade order request payload."""
        # Reuse client order ID between preview and place (E*TRADE requires match)
        if not client_order_id:
            client_order_id = str(uuid.uuid4())[:20]

        product: dict = {
            "securityType": order.security_type,
            "symbol": order.symbol.upper(),
        }

        # Add option-specific product fields
        if order.security_type == "OPTN":
            product["callPut"] = order.call_put
            product["expiryYear"] = order.expiry_year
            product["expiryMonth"] = order.expiry_month
            product["expiryDay"] = order.expiry_day
            product["strikePrice"] = order.strike_price

        instrument = {
            "Product": product,
            "orderAction": self._map_side_to_etrade(order.side),
            "quantityType": "QUANTITY",
            "quantity": order.quantity,
        }

        order_detail = {
            "orderTerm": self._map_duration_to_etrade(order.duration),
            "marketSession": order.market_session.value,
            "priceType": self._map_order_type_to_etrade(order.order_type),
            "allOrNone": str(order.all_or_none).lower(),
            "Instrument": [instrument],
        }

        # Add prices based on order type
        if order.limit_price is not None:
            order_detail["limitPrice"] = float(order.limit_price)

        if order.stop_price is not None:
            order_detail["stopPrice"] = float(order.stop_price)

        # Top-level orderType matches security type (EQ or OPTN)
        request = {
            "orderType": order.security_type,
            "clientOrderId": client_order_id,
            "Order": [order_detail],
        }

        # Add preview ID if placing order
        if preview_id:
            request["PreviewIds"] = [{"previewId": preview_id}]

        return {"PreviewOrderRequest": request} if not preview_id else {"PlaceOrderRequest": request}

    async def preview_order(
        self,
        account_id_key: str,
        order: OrderRequest,
    ) -> OrderPreview:
        """
        Preview an order before placing.

        Args:
            account_id_key: Account identifier
            order: Order request

        Returns:
            OrderPreview with estimated costs
        """
        # Validate order
        errors = order.validate()
        if errors:
            raise ValueError(f"Invalid order: {', '.join(errors)}")

        # Generate clientOrderId once — must reuse for place_order
        client_order_id = str(uuid.uuid4())[:20]
        request_payload = self._build_order_request(order, client_order_id=client_order_id)

        try:
            response = await self.client.preview_order(
                account_id_key,
                request_payload,
            )

            preview_response = response.get("PreviewOrderResponse", {})
            preview_ids = preview_response.get("PreviewIds", [])
            preview_id = preview_ids[0].get("previewId") if preview_ids else ""

            # Extract order details
            order_data = preview_response.get("Order", [{}])[0]

            # Get estimated costs
            estimated_commission = Decimal(str(order_data.get("estimatedCommission", 0)))
            estimated_total = Decimal(str(order_data.get("estimatedTotalAmount", 0)))

            preview = OrderPreview(
                preview_id=preview_id,
                preview_time=datetime.now(),
                order_type=order.order_type.value,
                symbol=order.symbol,
                quantity=order.quantity,
                order_action=self._map_side_to_etrade(order.side),
                price_type=self._map_order_type_to_etrade(order.order_type),
                limit_price=order.limit_price,
                stop_price=order.stop_price,
                estimated_commission=estimated_commission,
                estimated_total_amount=estimated_total,
                message=preview_response.get("messageType", ""),
                client_order_id=client_order_id,
            )

            logger.info(
                f"Order preview for {order.symbol}: "
                f"{order.quantity} shares, commission: ${estimated_commission}"
            )
            return preview

        except ETradeAPIError as e:
            logger.error(f"Order preview failed: {e}")
            raise

    async def place_order(
        self,
        account_id_key: str,
        order: OrderRequest,
        preview_id: str,
        client_order_id: Optional[str] = None,
    ) -> OrderResponse:
        """
        Place an order using a preview ID.

        Args:
            account_id_key: Account identifier
            order: Order request (must match preview)
            preview_id: Preview ID from preview_order
            client_order_id: Must match the ID used in preview_order

        Returns:
            OrderResponse with order ID
        """
        if not preview_id:
            raise ValueError("Preview ID is required to place order")

        request_payload = self._build_order_request(order, preview_id, client_order_id=client_order_id)

        try:
            response = await self.client.place_order(
                account_id_key,
                request_payload,
                preview_id,
            )

            place_response = response.get("PlaceOrderResponse", {})
            order_ids = place_response.get("OrderIds", [])
            order_id = order_ids[0].get("orderId") if order_ids else ""

            order_response = OrderResponse(
                order_id=str(order_id),
                placed_time=datetime.now(),
                status="SUBMITTED",
                symbol=order.symbol,
                quantity=order.quantity,
                order_action=self._map_side_to_etrade(order.side),
                price_type=self._map_order_type_to_etrade(order.order_type),
                limit_price=order.limit_price,
                stop_price=order.stop_price,
                message=place_response.get("messageType", ""),
            )

            logger.info(f"Order placed: {order.symbol} x{order.quantity}, order ID: {order_id}")
            return order_response

        except ETradeAPIError as e:
            logger.error(f"Order placement failed: {e}")
            raise

    async def get_order_status(
        self,
        account_id_key: str,
        order_id: str,
    ) -> OrderDetail:
        """
        Get status of a specific order.

        Args:
            account_id_key: Account identifier
            order_id: Order ID to check

        Returns:
            OrderDetail with current status
        """
        try:
            # Get all orders and find the specific one
            response = await self.client.get_orders(account_id_key)
            orders_response = response.get("OrdersResponse", {})
            orders = orders_response.get("Order", [])

            if isinstance(orders, dict):
                orders = [orders]

            for order_data in orders:
                if str(order_data.get("orderId")) == str(order_id):
                    return self._parse_order_detail(order_data)

            raise ValueError(f"Order not found: {order_id}")

        except ETradeAPIError as e:
            logger.error(f"Failed to get order status: {e}")
            raise

    async def get_orders(
        self,
        account_id_key: str,
        status: Optional[str] = None,
        count: int = 100,
    ) -> list[OrderDetail]:
        """
        Get list of orders.

        Args:
            account_id_key: Account identifier
            status: Filter by status (OPEN, EXECUTED, CANCELLED, etc.)
            count: Maximum orders to return

        Returns:
            List of OrderDetail
        """
        try:
            response = await self.client.get_orders(
                account_id_key,
                status=status,
                count=count,
            )
            orders_response = response.get("OrdersResponse", {})
            orders = orders_response.get("Order", [])

            if isinstance(orders, dict):
                orders = [orders]

            return [self._parse_order_detail(o) for o in orders]

        except ETradeAPIError as e:
            logger.error(f"Failed to get orders: {e}")
            raise

    async def cancel_order(
        self,
        account_id_key: str,
        order_id: str,
    ) -> bool:
        """
        Cancel an open order.

        Args:
            account_id_key: Account identifier
            order_id: Order ID to cancel

        Returns:
            True if cancelled successfully
        """
        try:
            response = await self.client.cancel_order(account_id_key, order_id)
            cancel_response = response.get("CancelOrderResponse", {})

            # Check for successful cancellation
            cancelled_order = cancel_response.get("orderId")
            if cancelled_order:
                logger.info(f"Order cancelled: {order_id}")
                return True

            logger.warning(f"Order cancellation response unclear: {response}")
            return False

        except ETradeAPIError as e:
            logger.error(f"Failed to cancel order: {e}")
            raise

    def _parse_order_detail(self, order_data: dict) -> OrderDetail:
        """Parse E*Trade order response into OrderDetail."""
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
                executed_time = datetime.fromtimestamp(order_data["executedTime"] / 1000)
            except (ValueError, TypeError):
                pass

        # Parse messages
        messages = []
        for msg in order_data.get("messages", {}).get("Message", []):
            if isinstance(msg, dict):
                messages.append(msg.get("description", ""))

        return OrderDetail(
            order_id=str(order_data.get("orderId", "")),
            order_type=order_detail.get("orderType", ""),
            status=order_data.get("orderStatus", ""),
            symbol=product.get("symbol", ""),
            quantity=instrument.get("orderedQuantity", 0),
            filled_quantity=instrument.get("filledQuantity", 0),
            order_action=instrument.get("orderAction", ""),
            price_type=order_detail.get("priceType", ""),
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

    async def preview_and_place(
        self,
        account_id_key: str,
        order: OrderRequest,
    ) -> OrderResponse:
        """
        Convenience method to preview and immediately place an order.

        Args:
            account_id_key: Account identifier
            order: Order request

        Returns:
            OrderResponse with order ID
        """
        preview = await self.preview_order(account_id_key, order)
        return await self.place_order(
            account_id_key, order, preview.preview_id,
            client_order_id=preview.client_order_id,
        )
