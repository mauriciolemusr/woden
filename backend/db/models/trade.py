"""
Woden Trading Assistant - Trade ORM Models

SQLAlchemy ORM models for trade proposals and trade entries.
"""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from backend.db.models.order import OrderModel


class TradeProposalModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for trade proposals.

    Represents a proposed trade awaiting confirmation before execution.
    """

    __tablename__ = "trade_proposals"

    # Symbol and trade direction
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(20), nullable=False)  # OrderSide enum value

    # Quantity and pricing
    quantity: Mapped[int] = mapped_column(nullable=False)
    entry_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )
    take_profit: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )

    # AI reasoning stored as JSONB
    rationale: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    # Status and lifecycle
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="proposed", index=True
    )

    # Deduplication fingerprint
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Confirmation tracking
    confirmation_source: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )  # 'ui' | 'whatsapp'
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    trade_entries: Mapped[list["TradeEntryModel"]] = relationship(
        "TradeEntryModel", back_populates="proposal", cascade="all, delete-orphan"
    )
    orders: Mapped[list["OrderModel"]] = relationship(
        "OrderModel", back_populates="proposal", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<TradeProposalModel(id={self.id}, symbol={self.symbol}, "
            f"side={self.side}, status={self.status})>"
        )


class TradeEntryModel(Base, UUIDMixin):
    """
    SQLAlchemy model for completed trade entries.

    Records actual execution details after a proposal is filled.
    """

    __tablename__ = "trade_entries"

    # Foreign key to proposal
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trade_proposals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Actual execution details
    actual_entry_price: Mapped[Decimal] = mapped_column(
        Numeric(precision=12, scale=4), nullable=False
    )
    actual_quantity: Mapped[int] = mapped_column(nullable=False)

    # Timestamp when order was filled
    filled_at: Mapped[datetime] = mapped_column(nullable=False)

    # Confirmation tracking
    confirmation_source: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )  # 'ui' | 'whatsapp'
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Full proposal snapshot at confirmation time
    proposal_context: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    # Slippage: (fill_price - proposed_price) * 100, in cents
    slippage_cents: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=10, scale=2), nullable=True
    )

    # Relationship back to proposal
    proposal: Mapped["TradeProposalModel"] = relationship(
        "TradeProposalModel", back_populates="trade_entries"
    )

    def __repr__(self) -> str:
        return (
            f"<TradeEntryModel(id={self.id}, proposal_id={self.proposal_id}, "
            f"price={self.actual_entry_price}, qty={self.actual_quantity})>"
        )
