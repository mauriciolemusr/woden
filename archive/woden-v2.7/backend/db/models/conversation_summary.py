"""
Woden v2 — Conversation Summary ORM Model

Stores per-session summaries generated when older messages are dropped
during token windowing. Provides continuity across long sessions and
daily session boundaries.
"""

from typing import Optional
import uuid

from sqlalchemy import Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class ConversationSummaryModel(Base, UUIDMixin, TimestampMixin):
    """SQLAlchemy model for conversation session summaries."""

    __tablename__ = "conversation_summaries"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )

    summary: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    messages_summarized: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    token_estimate: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<ConversationSummaryModel(id={self.id}, "
            f"session_id={self.session_id}, "
            f"messages={self.messages_summarized})>"
        )
