"""
Woden Trading Assistant - Position Models

Pydantic models for position and stop monitor tracking.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional
import uuid

from pydantic import BaseModel, Field, ConfigDict, field_validator

from .enums import OrderSide, StopType, PositionStatus


class StopMonitor(BaseModel):
    """
    Stop loss/take profit monitor for a position.

    Monitors price and triggers exit orders when conditions are met.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    position_id: str = Field(..., description="Associated position ID")

    # Stop loss
    stop_type: StopType = Field(...)
    stop_price: Optional[Decimal] = Field(None, description="Current stop price")
    stop_percentage: Optional[Decimal] = Field(None, ge=0, le=100)
    trail_amount: Optional[Decimal] = Field(None, ge=0, description="Trail amount in dollars")
    trailing_high: Optional[Decimal] = Field(None, description="High water mark for trailing stops")

    # Take profit targets
    take_profit_1: Optional[Decimal] = Field(None)
    take_profit_1_pct: Optional[Decimal] = Field(None, ge=0, le=100)
    take_profit_2: Optional[Decimal] = Field(None)
    take_profit_2_pct: Optional[Decimal] = Field(None, ge=0, le=100)
    take_profit_3: Optional[Decimal] = Field(None)
    take_profit_3_pct: Optional[Decimal] = Field(None, ge=0, le=100)

    # Status
    is_active: bool = Field(default=True)
    triggered_at: Optional[datetime] = Field(None)
    trigger_reason: Optional[str] = Field(None)

    @classmethod
    def create(
        cls,
        position_id: str,
        stop_type: StopType,
        stop_price: Optional[Decimal] = None,
        stop_percentage: Optional[Decimal] = None,
        trail_amount: Optional[Decimal] = None,
        **kwargs
    ) -> "StopMonitor":
        """Create a new stop monitor."""
        return cls(
            position_id=position_id,
            stop_type=stop_type,
            stop_price=stop_price,
            stop_percentage=stop_percentage,
            trail_amount=trail_amount,
            **kwargs
        )

    def update_trailing(self, current_price: Decimal) -> "StopMonitor":
        """Update trailing stop high water mark."""
        if self.stop_type != StopType.TRAILING or not self.trail_amount:
            return self

        if self.trailing_high is None or current_price > self.trailing_high:
            return self.model_copy(update={
                "stop_price": current_price - self.trail_amount,
                "trailing_high": current_price
            })
        return self

    def check_stop(self, current_price: Decimal) -> bool:
        """Check if stop loss has been triggered."""
        if not self.is_active or not self.stop_price:
            return False
        return current_price <= self.stop_price

    def check_take_profit(self, current_price: Decimal) -> Optional[int]:
        """
        Check if any take profit level is hit.

        Returns the take profit level (1, 2, or 3) if triggered, else None.
        """
        if not self.is_active:
            return None

        if self.take_profit_1 and current_price >= self.take_profit_1:
            return 1
        if self.take_profit_2 and current_price >= self.take_profit_2:
            return 2
        if self.take_profit_3 and current_price >= self.take_profit_3:
            return 3
        return None

    def trigger(self, reason: str) -> "StopMonitor":
        """Mark the stop monitor as triggered."""
        return self.model_copy(update={
            "is_active": False,
            "triggered_at": datetime.utcnow(),
            "trigger_reason": reason
        })


class Position(BaseModel):
    """
    Open position representation.

    Immutable - state transitions return new instances.
    Tracks entry details, current P&L, and associated stop monitors.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    proposal_id: str = Field(..., description="Original proposal ID")
    symbol: str = Field(...)
    side: OrderSide = Field(...)

    # Quantity
    quantity: int = Field(..., ge=0, description="Current position size")
    entry_quantity: int = Field(..., gt=0, description="Original entry quantity")

    # Pricing
    entry_price: Decimal = Field(..., gt=0)
    current_price: Optional[Decimal] = Field(None)
    average_cost: Decimal = Field(default=Decimal("0"))

    # P&L
    unrealized_pnl: Decimal = Field(default=Decimal("0"))
    unrealized_pnl_percent: Decimal = Field(default=Decimal("0"))
    realized_pnl: Decimal = Field(default=Decimal("0"))

    # Status
    status: PositionStatus = Field(default=PositionStatus.OPEN)

    # Stop monitor
    stop_monitor: Optional[StopMonitor] = Field(None)

    # Strategy tracking
    strategy_name: Optional[str] = Field(None)

    # Timestamps
    opened_at: datetime = Field(default_factory=datetime.utcnow)
    closed_at: Optional[datetime] = Field(None)
    last_updated: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("symbol", mode="before")
    @classmethod
    def uppercase_symbol(cls, v: str) -> str:
        return v.upper() if v else v

    @classmethod
    def create(
        cls,
        proposal_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        entry_price: Decimal,
        **kwargs
    ) -> "Position":
        """Create a new position."""
        return cls(
            proposal_id=proposal_id,
            symbol=symbol,
            side=side,
            quantity=quantity,
            entry_quantity=quantity,
            entry_price=entry_price,
            average_cost=entry_price,
            **kwargs
        )

    def update_price(self, current_price: Decimal) -> "Position":
        """Return new Position with updated price and P&L."""
        if self.side == OrderSide.BUY:
            pnl = (current_price - self.entry_price) * self.quantity
        else:
            pnl = (self.entry_price - current_price) * self.quantity

        cost_basis = self.entry_price * self.quantity
        pnl_pct = (pnl / cost_basis) * 100 if cost_basis else Decimal("0")

        # Update stop monitor for trailing stops
        new_stop = self.stop_monitor.update_trailing(current_price) if self.stop_monitor else None

        return self.model_copy(update={
            "current_price": current_price,
            "unrealized_pnl": pnl,
            "unrealized_pnl_percent": pnl_pct,
            "stop_monitor": new_stop,
            "last_updated": datetime.utcnow()
        })

    def partial_close(self, close_quantity: int, close_price: Decimal) -> "Position":
        """Return new Position after partial close."""
        remaining = self.quantity - close_quantity

        # Calculate realized P&L for closed portion
        if self.side == OrderSide.BUY:
            closed_pnl = (close_price - self.entry_price) * close_quantity
        else:
            closed_pnl = (self.entry_price - close_price) * close_quantity

        new_realized = self.realized_pnl + closed_pnl

        if remaining <= 0:
            # Fully closed
            return self.model_copy(update={
                "quantity": 0,
                "current_price": close_price,
                "unrealized_pnl": Decimal("0"),
                "unrealized_pnl_percent": Decimal("0"),
                "realized_pnl": new_realized,
                "status": PositionStatus.CLOSED,
                "stop_monitor": None,
                "closed_at": datetime.utcnow(),
                "last_updated": datetime.utcnow()
            })

        return self.model_copy(update={
            "quantity": remaining,
            "current_price": close_price,
            "realized_pnl": new_realized,
            "last_updated": datetime.utcnow()
        })

    def with_stop_monitor(self, stop_monitor: StopMonitor) -> "Position":
        """Return new Position with stop monitor attached."""
        return self.model_copy(update={"stop_monitor": stop_monitor})

    def mark_closing(self) -> "Position":
        """Mark position as closing (exit order placed)."""
        return self.model_copy(update={
            "status": PositionStatus.CLOSING,
            "last_updated": datetime.utcnow()
        })

    @property
    def is_open(self) -> bool:
        """Whether the position is still open."""
        return self.status == PositionStatus.OPEN and self.quantity > 0

    @property
    def total_pnl(self) -> Decimal:
        """Total P&L (realized + unrealized)."""
        return self.realized_pnl + self.unrealized_pnl

    @property
    def market_value(self) -> Optional[Decimal]:
        """Current market value of position."""
        if self.current_price is None:
            return None
        return self.current_price * self.quantity
