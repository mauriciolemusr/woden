"""
Woden Trading Assistant - Order Models

Pydantic models for orders and order fills for broker interactions.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional
import uuid

from pydantic import BaseModel, Field, ConfigDict, field_validator

from .enums import OrderStatus, OrderSide, OrderType, OrderDuration


class OrderFill(BaseModel):
    """A single fill/execution of an order."""

    model_config = ConfigDict(frozen=True)

    fill_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    order_id: str = Field(..., description="Parent order ID")
    quantity: int = Field(..., gt=0, description="Filled quantity")
    price: Decimal = Field(..., gt=0, description="Fill price")
    commission: Decimal = Field(default=Decimal("0"), ge=0)
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    @classmethod
    def create(
        cls,
        order_id: str,
        quantity: int,
        price: Decimal,
        commission: Decimal = Decimal("0"),
        timestamp: Optional[datetime] = None
    ) -> "OrderFill":
        """Create a new order fill."""
        return cls(
            order_id=order_id,
            quantity=quantity,
            price=price,
            commission=commission,
            timestamp=timestamp or datetime.utcnow()
        )


class Order(BaseModel):
    """
    Order submitted to the broker.

    Immutable - state transitions return new instances.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    proposal_id: str = Field(..., description="Associated proposal ID")
    broker_order_id: Optional[str] = Field(None, description="ID assigned by broker")

    # Order details
    symbol: str = Field(...)
    side: OrderSide = Field(...)
    order_type: OrderType = Field(...)
    quantity: int = Field(..., gt=0)
    duration: OrderDuration = Field(default=OrderDuration.DAY)

    # Pricing
    limit_price: Optional[Decimal] = Field(None)
    stop_price: Optional[Decimal] = Field(None)

    # Status
    status: OrderStatus = Field(default=OrderStatus.SUBMITTED)
    filled_quantity: int = Field(default=0, ge=0)
    average_fill_price: Optional[Decimal] = Field(None)

    # Fills
    fills: list[OrderFill] = Field(default_factory=list)

    # Timestamps
    created_at: datetime = Field(default_factory=datetime.utcnow)
    submitted_at: Optional[datetime] = Field(None)
    filled_at: Optional[datetime] = Field(None)
    cancelled_at: Optional[datetime] = Field(None)

    # Error info
    error_message: Optional[str] = Field(None)

    @field_validator("symbol", mode="before")
    @classmethod
    def uppercase_symbol(cls, v: str) -> str:
        return v.upper() if v else v

    @classmethod
    def from_proposal(
        cls,
        proposal_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        **kwargs
    ) -> "Order":
        """Create an order from a trade proposal."""
        now = datetime.utcnow()
        return cls(
            proposal_id=proposal_id,
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            created_at=now,
            submitted_at=now,
            **kwargs
        )

    @property
    def remaining_quantity(self) -> int:
        """Quantity remaining to be filled."""
        return self.quantity - self.filled_quantity

    @property
    def is_complete(self) -> bool:
        """Whether order is in a terminal state."""
        return self.status in (
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.FAILED,
            OrderStatus.EXPIRED
        )

    @property
    def is_open(self) -> bool:
        """Whether order is still active."""
        return self.status in (
            OrderStatus.SUBMITTED,
            OrderStatus.OPEN,
            OrderStatus.PARTIALLY_FILLED
        )

    def with_broker_id(self, broker_order_id: str) -> "Order":
        """Return new order with broker ID set."""
        return self.model_copy(update={
            "broker_order_id": broker_order_id,
            "status": OrderStatus.OPEN
        })

    def with_fill(self, fill: OrderFill) -> "Order":
        """Return new Order with an additional fill."""
        new_fills = self.fills + [fill]
        new_filled_qty = self.filled_quantity + fill.quantity

        # Calculate new average fill price
        total_value = sum(f.price * f.quantity for f in new_fills)
        new_avg_price = total_value / new_filled_qty if new_filled_qty > 0 else None

        # Determine new status
        if new_filled_qty >= self.quantity:
            new_status = OrderStatus.FILLED
            filled_at = fill.timestamp
        elif new_filled_qty > 0:
            new_status = OrderStatus.PARTIALLY_FILLED
            filled_at = None
        else:
            new_status = self.status
            filled_at = None

        return self.model_copy(update={
            "fills": new_fills,
            "filled_quantity": new_filled_qty,
            "average_fill_price": new_avg_price,
            "status": new_status,
            "filled_at": filled_at or self.filled_at
        })

    def with_status(self, new_status: OrderStatus, error_message: Optional[str] = None) -> "Order":
        """Return new order with updated status."""
        updates = {"status": new_status}
        if error_message:
            updates["error_message"] = error_message
        if new_status == OrderStatus.CANCELLED:
            updates["cancelled_at"] = datetime.utcnow()
        return self.model_copy(update=updates)


class OrderPreview(BaseModel):
    """Preview of order costs and impact before submission."""

    model_config = ConfigDict(frozen=True)

    estimated_total_cost: Decimal = Field(..., description="Total cost including commission")
    estimated_commission: Decimal = Field(..., ge=0)
    estimated_price: Decimal = Field(..., gt=0)
    buying_power_required: Decimal = Field(..., ge=0)
    margin_required: Optional[Decimal] = Field(None, ge=0)
    warnings: list[str] = Field(default_factory=list)

    @property
    def has_warnings(self) -> bool:
        """Check if there are any warnings."""
        return len(self.warnings) > 0
