"""
Woden Trading Assistant - Daily Trading Log ORM Model

SQLAlchemy ORM model for session-scoped daily notes and activity.
Implements a pre-compaction pattern where entries accumulate during
the day and get summarized at session end.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, String, Text, func, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin


class DailyTradingLogModel(Base, UUIDMixin):
    """
    SQLAlchemy model for daily trading logs.

    Stores daily activity, notes, and context that accumulate
    throughout a trading session. At session end, entries are
    summarized and relevant facts promoted to long-term memory.

    Entry structure (in JSONB array):
    {
        "timestamp": "2026-02-01T14:30:00Z",
        "type": "trade|note|alert|observation",
        "content": "...",
        "metadata": {...}
    }
    """

    __tablename__ = "daily_trading_logs"

    # Date for this log (one per day)
    log_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        unique=True,
        index=True,
    )

    # Array of log entries accumulated during the day
    entries: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    # AI-generated summary of the day's activity
    summary: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    # Key insights extracted from the day
    key_insights: Mapped[Optional[list]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Trading statistics for the day
    stats: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Market conditions observed
    market_conditions: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Trading mode used (supervised/paper/live)
    trading_mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="supervised",
    )

    # Whether this log has been finalized/compacted
    is_finalized: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
    )

    # When the log was finalized
    finalized_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_daily_logs_finalized", "is_finalized"),
        Index("ix_daily_logs_date_finalized", "log_date", "is_finalized"),
    )

    def __repr__(self) -> str:
        entry_count = len(self.entries) if self.entries else 0
        return (
            f"<DailyTradingLogModel(id={self.id}, date={self.log_date}, "
            f"entries={entry_count}, finalized={self.is_finalized})>"
        )
