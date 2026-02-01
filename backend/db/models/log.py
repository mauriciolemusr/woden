"""
Woden Trading Assistant - Log ORM Models

SQLAlchemy models for persistent logging.
"""

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin


class LogLevel(str, enum.Enum):
    """Log severity levels."""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class LogEntryModel(Base, UUIDMixin):
    """
    Persistent log entry.

    Stores application logs in the database for querying and analysis.
    """

    __tablename__ = "log_entries"

    level: Mapped[LogLevel] = mapped_column(
        Enum(LogLevel, name="log_level", create_constraint=True),
        nullable=False,
    )

    category: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Log category: trading, broker, system, etc.",
    )

    message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    metadata_: Mapped[Optional[dict]] = mapped_column(
        "metadata",
        JSONB,
        nullable=True,
        comment="Additional structured log data",
    )

    # Create composite index on timestamp for efficient querying
    __table_args__ = (
        Index("ix_log_entries_timestamp", "timestamp"),
        Index("ix_log_entries_level_timestamp", "level", "timestamp"),
        Index("ix_log_entries_category_timestamp", "category", "timestamp"),
    )
