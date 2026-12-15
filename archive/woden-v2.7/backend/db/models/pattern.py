"""
Woden Trading Assistant - Pattern ORM Models

SQLAlchemy models for pattern detection and mistake tracking.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class PatternType(str, enum.Enum):
    """Types of detected patterns."""

    TECHNICAL = "technical"
    BEHAVIORAL = "behavioral"
    SEASONAL = "seasonal"
    FUNDAMENTAL = "fundamental"
    CORRELATION = "correlation"


class MistakeCategory(str, enum.Enum):
    """Categories of trading mistakes."""

    ENTRY_TIMING = "entry_timing"
    EXIT_TIMING = "exit_timing"
    POSITION_SIZING = "position_sizing"
    RISK_MANAGEMENT = "risk_management"
    EMOTIONAL = "emotional"
    ANALYSIS = "analysis"
    EXECUTION = "execution"


class MistakeSeverity(str, enum.Enum):
    """Severity levels for mistakes."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PatternModel(Base, UUIDMixin, TimestampMixin):
    """
    Detected trading pattern.

    Records patterns identified through market analysis or behavioral analysis.
    """

    __tablename__ = "patterns"

    type: Mapped[PatternType] = mapped_column(
        Enum(PatternType, name="pattern_type", create_constraint=True),
        nullable=False,
    )

    symbol: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    significance: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        comment="Pattern significance score 0.0000 to 1.0000",
    )

    confidence: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        comment="Detection confidence score 0.0000 to 1.0000",
    )

    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )


class MistakeModel(Base, UUIDMixin, TimestampMixin):
    """
    Trading mistake record.

    Tracks mistakes made during trading for learning and persona evolution.
    """

    __tablename__ = "mistakes"

    trade_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trades.id", ondelete="SET NULL"),
        nullable=True,
        comment="Associated trade if applicable",
    )

    category: Mapped[MistakeCategory] = mapped_column(
        Enum(MistakeCategory, name="mistake_category", create_constraint=True),
        nullable=False,
    )

    severity: Mapped[MistakeSeverity] = mapped_column(
        Enum(MistakeSeverity, name="mistake_severity", create_constraint=True),
        nullable=False,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    lesson_learned: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Key takeaway from the mistake",
    )
