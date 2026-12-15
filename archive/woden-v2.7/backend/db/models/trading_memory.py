"""
Woden Trading Assistant - Trading Memory ORM Model

SQLAlchemy ORM model for long-term persistent facts and decisions.
Uses pgvector for semantic search capabilities.
"""

from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import DateTime, String, Text, func, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class TradingMemoryModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for Woden's long-term memory.

    Stores persistent facts, decisions, and learned patterns that
    should be remembered across sessions. Supports semantic search
    via pgvector embeddings.

    Categories:
    - decision: Trade decisions and their rationale
    - pattern: Recognized market patterns
    - preference: User preferences and constraints
    - insight: Market insights and observations
    - lesson: Lessons learned from trades
    """

    __tablename__ = "trading_memories"

    # Category for organizing memories
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )

    # Main content of the memory
    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    # Summary for quick lookup (optional)
    summary: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )

    # Optional symbol association
    symbol: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
        index=True,
    )

    # Metadata for additional context
    metadata_: Mapped[Optional[dict]] = mapped_column(
        "metadata",
        JSONB,
        nullable=True,
    )

    # Importance score (0.0 - 1.0) for prioritizing memories
    importance: Mapped[float] = mapped_column(
        nullable=False,
        default=0.5,
    )

    # Embedding vector for semantic search (stored as JSONB array)
    # Will be converted to proper vector type when pgvector is available
    embedding: Mapped[Optional[list]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Track when this memory was last accessed for LRU-style eviction
    last_accessed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Optional reference to related trade
    trade_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )

    __table_args__ = (
        Index("ix_trading_memories_category_created", "category", "created_at"),
        Index("ix_trading_memories_importance", "importance"),
    )

    def __repr__(self) -> str:
        return (
            f"<TradingMemoryModel(id={self.id}, category={self.category}, "
            f"summary={self.summary[:50] if self.summary else 'None'}...)>"
        )
