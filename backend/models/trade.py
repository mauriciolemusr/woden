"""
Woden Trading Assistant - Trade Models

Pydantic models for trade proposals and trade entries.
"""
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional
import uuid
import hashlib

from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator

from .enums import (
    OrderStatus, OrderSide, OrderType, TriggerType, StopType, TakeProfitType
)


class StopLoss(BaseModel):
    """Stop loss configuration."""

    model_config = ConfigDict(frozen=True)

    stop_type: StopType = Field(..., description="Type of stop loss")
    price: Optional[Decimal] = Field(None, description="Fixed stop price")
    percentage: Optional[Decimal] = Field(None, ge=0, le=100, description="Stop as percentage from entry")
    trail_amount: Optional[Decimal] = Field(None, ge=0, description="Trail amount for trailing stops")
    atr_multiplier: Optional[Decimal] = Field(None, ge=0, description="ATR multiplier for ATR-based stops")


class TakeProfitTarget(BaseModel):
    """Single take profit target."""

    model_config = ConfigDict(frozen=True)

    price: Decimal = Field(..., description="Target price")
    percentage: Decimal = Field(..., ge=0, le=100, description="Percentage of position to close")


class TakeProfit(BaseModel):
    """Take profit configuration with multiple targets."""

    model_config = ConfigDict(frozen=True)

    take_profit_type: TakeProfitType = Field(default=TakeProfitType.FIXED_PRICE)
    targets: list[TakeProfitTarget] = Field(default_factory=list)


class TradeRationale(BaseModel):
    """AI-generated reasoning for the trade."""

    model_config = ConfigDict(frozen=True)

    thesis: str = Field(..., description="Main investment thesis")
    catalysts: list[str] = Field(default_factory=list, description="Expected catalysts")
    risks: list[str] = Field(default_factory=list, description="Identified risks")
    confidence: Decimal = Field(..., ge=0, le=1, description="Confidence score 0-1")
    strategy_name: str = Field(..., description="Strategy that generated this trade")


class TradeProposal(BaseModel):
    """
    Trade proposal requiring confirmation before execution.

    Immutable - state transitions return new instances.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="Unique proposal ID")
    symbol: str = Field(..., description="Ticker symbol")
    side: OrderSide = Field(..., description="Buy or sell")
    order_type: OrderType = Field(..., description="Order type")
    quantity: int = Field(..., gt=0, description="Number of shares")

    # Pricing
    limit_price: Optional[Decimal] = Field(None, description="Limit price for limit orders")
    stop_price: Optional[Decimal] = Field(None, description="Stop trigger price")

    # Risk management
    stop_loss: Optional[StopLoss] = Field(None, description="Stop loss configuration")
    take_profit: Optional[TakeProfit] = Field(None, description="Take profit configuration")

    # Analysis
    rationale: Optional[TradeRationale] = Field(None, description="AI reasoning")
    entry_price_at_proposal: Optional[Decimal] = Field(None, description="Price when proposed")

    # Lifecycle
    status: OrderStatus = Field(default=OrderStatus.PROPOSED, description="Current status")
    trigger_type: TriggerType = Field(default=TriggerType.MANUAL, description="What triggered proposal")

    # Timestamps
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = Field(None, description="When proposal expires")
    confirmed_at: Optional[datetime] = Field(None, description="When confirmed")

    # Deduplication
    fingerprint: str = Field(default="", description="Hash for dedup detection")
    idempotency_key: str = Field(default_factory=lambda: str(uuid.uuid4()))

    @field_validator("symbol", mode="before")
    @classmethod
    def uppercase_symbol(cls, v: str) -> str:
        return v.upper() if v else v

    @model_validator(mode="after")
    def compute_fingerprint(self) -> "TradeProposal":
        """Compute fingerprint if not provided."""
        if not self.fingerprint:
            data = f"{self.symbol}:{self.side.value}:{self.order_type.value}:{self.quantity}"
            if self.limit_price:
                data += f":{self.limit_price}"
            fp = hashlib.sha256(data.encode()).hexdigest()[:16]
            object.__setattr__(self, "fingerprint", fp)
        return self

    @classmethod
    def create(
        cls,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: int,
        expires_in_seconds: int = 600,
        **kwargs
    ) -> "TradeProposal":
        """Factory method to create a new trade proposal."""
        now = datetime.utcnow()
        return cls(
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            created_at=now,
            expires_at=now + timedelta(seconds=expires_in_seconds),
            **kwargs
        )

    def with_status(self, new_status: OrderStatus, **kwargs) -> "TradeProposal":
        """Return new proposal with updated status."""
        updates = {"status": new_status}
        if new_status == OrderStatus.CONFIRMED:
            updates["confirmed_at"] = datetime.utcnow()
        updates.update(kwargs)
        return self.model_copy(update=updates)

    @property
    def is_expired(self) -> bool:
        """Check if proposal has expired."""
        if self.expires_at is None:
            return False
        return datetime.utcnow() > self.expires_at

    @property
    def time_remaining(self) -> Optional[timedelta]:
        """Time remaining until expiry."""
        if self.expires_at is None:
            return None
        remaining = self.expires_at - datetime.utcnow()
        return remaining if remaining.total_seconds() > 0 else timedelta(0)


class TradeEntry(BaseModel):
    """
    Completed trade entry for the journal.

    Records executed trades with entry/exit details and P&L.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    proposal_id: str = Field(..., description="Associated proposal ID")
    symbol: str = Field(...)
    side: OrderSide = Field(...)

    # Entry details
    entry_quantity: int = Field(..., gt=0)
    entry_price: Decimal = Field(..., gt=0)
    entry_time: datetime = Field(...)

    # Exit details (None if position still open)
    exit_quantity: Optional[int] = Field(None)
    exit_price: Optional[Decimal] = Field(None)
    exit_time: Optional[datetime] = Field(None)

    # P&L
    realized_pnl: Optional[Decimal] = Field(None)
    realized_pnl_percent: Optional[Decimal] = Field(None)

    # Commission/fees
    entry_commission: Decimal = Field(default=Decimal("0"))
    exit_commission: Decimal = Field(default=Decimal("0"))

    # Strategy tracking
    strategy_name: Optional[str] = Field(None)

    # Hash chain for audit
    previous_hash: str = Field(default="")
    entry_hash: str = Field(default="")

    @classmethod
    def from_proposal(
        cls,
        proposal: TradeProposal,
        entry_price: Decimal,
        entry_quantity: int,
        entry_time: Optional[datetime] = None
    ) -> "TradeEntry":
        """Create a trade entry from an executed proposal."""
        return cls(
            proposal_id=proposal.id,
            symbol=proposal.symbol,
            side=proposal.side,
            entry_quantity=entry_quantity,
            entry_price=entry_price,
            entry_time=entry_time or datetime.utcnow(),
            strategy_name=proposal.rationale.strategy_name if proposal.rationale else None
        )

    def with_exit(
        self,
        exit_price: Decimal,
        exit_quantity: Optional[int] = None,
        exit_time: Optional[datetime] = None,
        exit_commission: Decimal = Decimal("0")
    ) -> "TradeEntry":
        """Return new entry with exit details filled in."""
        qty = exit_quantity or self.entry_quantity

        # Calculate P&L
        if self.side == OrderSide.BUY:
            pnl = (exit_price - self.entry_price) * qty
        else:
            pnl = (self.entry_price - exit_price) * qty

        pnl -= self.entry_commission + exit_commission
        pnl_pct = (pnl / (self.entry_price * qty)) * 100 if self.entry_price else Decimal("0")

        return self.model_copy(update={
            "exit_quantity": qty,
            "exit_price": exit_price,
            "exit_time": exit_time or datetime.utcnow(),
            "exit_commission": exit_commission,
            "realized_pnl": pnl,
            "realized_pnl_percent": pnl_pct
        })
