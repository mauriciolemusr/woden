"""
Woden Trading Assistant - Market ORM Models

SQLAlchemy models for watchlists and market quotes.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Boolean, BigInteger, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base, UUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from .market import WatchlistModel


class WatchlistModel(Base, UUIDMixin, TimestampMixin):
    """
    Watchlist for tracking symbols of interest.

    Users can have multiple watchlists with one default.
    """

    __tablename__ = "watchlists"

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    # Relationships
    items: Mapped[list["WatchlistItemModel"]] = relationship(
        "WatchlistItemModel",
        back_populates="watchlist",
        cascade="all, delete-orphan",
    )


class WatchlistItemModel(Base, UUIDMixin, TimestampMixin):
    """
    Individual item in a watchlist.

    Contains the symbol and optional price alerts.
    """

    __tablename__ = "watchlist_items"

    watchlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("watchlists.id", ondelete="CASCADE"),
        nullable=False,
    )

    symbol: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    alert_prices: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
        comment="Price alert configuration: {above: [], below: []}",
    )

    # Relationships
    watchlist: Mapped["WatchlistModel"] = relationship(
        "WatchlistModel",
        back_populates="items",
    )


class QuoteModel(Base, UUIDMixin, TimestampMixin):
    """
    Cached market quote for a symbol.

    Stores the latest price data for quick lookups.
    """

    __tablename__ = "quotes"

    symbol: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        nullable=False,
        index=True,
    )

    last_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        nullable=False,
    )

    bid: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(18, 6),
        nullable=True,
    )

    ask: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(18, 6),
        nullable=True,
    )

    volume: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        nullable=True,
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
