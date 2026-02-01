"""
Woden Trading Assistant - Position ORM Models

SQLAlchemy ORM models for positions and stop monitors.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional
import uuid

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Boolean, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base, UUIDMixin, TimestampMixin


class PositionModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for open positions.

    Tracks position lifecycle from entry to exit.
    """

    __tablename__ = "positions"

    # Foreign key to proposal
    proposal_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trade_proposals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True
    )

    side: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # OrderSide enum value

    # Quantity
    quantity: Mapped[int] = mapped_column(nullable=False)
    entry_quantity: Mapped[int] = mapped_column(nullable=False)

    # Pricing
    entry_price: Mapped[Decimal] = mapped_column(
        Numeric(precision=12, scale=4), nullable=False
    )
    current_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    average_cost: Mapped[Decimal] = mapped_column(
        Numeric(precision=12, scale=4), nullable=False
    )

    # P&L
    unrealized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(precision=14, scale=4), nullable=False, default=Decimal("0")
    )
    unrealized_pnl_percent: Mapped[Decimal] = mapped_column(
        Numeric(precision=10, scale=4), nullable=False, default=Decimal("0")
    )
    realized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(precision=14, scale=4), nullable=False, default=Decimal("0")
    )

    # Status (open, closing, closed)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", index=True
    )

    # Strategy tracking
    strategy_name: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )

    # Timestamps
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    closed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    stop_monitor: Mapped[Optional["StopMonitorModel"]] = relationship(
        "StopMonitorModel",
        back_populates="position",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<PositionModel(id={self.id}, symbol={self.symbol}, "
            f"side={self.side}, quantity={self.quantity}, status={self.status})>"
        )


class StopMonitorModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for stop loss/take profit monitors.

    Tracks stop levels and triggers for a position.
    """

    __tablename__ = "stop_monitors"

    # Foreign key to position
    position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("positions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # Stop loss configuration
    stop_type: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # StopType enum value

    stop_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    stop_percentage: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=6, scale=4), nullable=True
    )
    trail_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    trailing_high: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )

    # Take profit targets
    take_profit_1: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    take_profit_1_pct: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=6, scale=4), nullable=True
    )
    take_profit_2: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    take_profit_2_pct: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=6, scale=4), nullable=True
    )
    take_profit_3: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    take_profit_3_pct: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=6, scale=4), nullable=True
    )

    # Status
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    triggered_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trigger_reason: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )

    # Relationship back to position
    position: Mapped["PositionModel"] = relationship(
        "PositionModel", back_populates="stop_monitor"
    )

    def __repr__(self) -> str:
        return (
            f"<StopMonitorModel(id={self.id}, position_id={self.position_id}, "
            f"stop_type={self.stop_type}, stop_price={self.stop_price})>"
        )
