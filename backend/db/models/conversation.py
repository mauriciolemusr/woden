"""
Woden Trading Assistant - Conversation Message ORM Model

SQLAlchemy ORM model for conversation messages in the living feed.
Stores all messages exchanged between user, Woden (assistant), system events,
and tool interactions.
"""

from typing import Optional
import uuid

from sqlalchemy import String, Text, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class ConversationMessageModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for conversation messages.

    Stores every message in the living feed including user chat,
    assistant responses, tool calls/results, system events,
    trade proposals, and heartbeat updates.
    """

    __tablename__ = "conversation_messages"

    # Session grouping
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )

    # Who sent the message
    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # Message content
    content: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    # What kind of message this is
    message_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        index=True,
    )

    # Tool call data (for tool_use messages)
    tool_calls: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Flexible metadata (tokens used, latency, etc.)
    metadata_: Mapped[Optional[dict]] = mapped_column(
        "metadata",
        JSONB,
        nullable=True,
    )

    __table_args__ = (
        Index("ix_conversation_messages_session_created", "session_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<ConversationMessageModel(id={self.id}, role={self.role}, "
            f"type={self.message_type})>"
        )
