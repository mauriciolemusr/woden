"""
Woden Trading Assistant - Order ORM Models

SQLAlchemy ORM models for orders and order fills.
"""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base, UUIDMixin

if TYPE_CHECKING:
    from backend.db.models.trade import TradeProposalModel


class OrderModel(Base, UUIDMixin):
    """
    SQLAlchemy model for orders submitted to the broker.

    Tracks the order lifecycle from submission to completion.
    """

    __tablename__ = "orders"

    # Foreign key to proposal
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trade_proposals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Broker-assigned order ID
    broker_order_id: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, index=True
    )

    # Order type (market, limit, stop, stop_limit, trailing_stop)
    order_type: Mapped[str] = mapped_column(String(30), nullable=False)

    # Order status (submitted, open, filled, cancelled, etc.)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="submitted", index=True
    )

    # Limit price for limit orders
    limit_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=12, scale=4), nullable=True
    )

    # Timestamp when order was created
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Relationships
    proposal: Mapped["TradeProposalModel"] = relationship(
        "TradeProposalModel", back_populates="orders"
    )
    fills: Mapped[list["OrderFillModel"]] = relationship(
        "OrderFillModel", back_populates="order", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<OrderModel(id={self.id}, broker_id={self.broker_order_id}, "
            f"type={self.order_type}, status={self.status})>"
        )


class OrderFillModel(Base, UUIDMixin):
    """
    SQLAlchemy model for order fills/executions.

    Records partial or complete fills of an order.
    """

    __tablename__ = "order_fills"

    # Foreign key to order
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Fill details
    filled_qty: Mapped[int] = mapped_column(nullable=False)
    fill_price: Mapped[Decimal] = mapped_column(
        Numeric(precision=12, scale=4), nullable=False
    )
    commission: Mapped[Decimal] = mapped_column(
        Numeric(precision=10, scale=4), nullable=False, default=Decimal("0")
    )

    # Timestamp when fill occurred
    filled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Relationship back to order
    order: Mapped["OrderModel"] = relationship(
        "OrderModel", back_populates="fills"
    )

    def __repr__(self) -> str:
        return (
            f"<OrderFillModel(id={self.id}, order_id={self.order_id}, "
            f"qty={self.filled_qty}, price={self.fill_price})>"
        )
