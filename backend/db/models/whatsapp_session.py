"""
Woden Trading Assistant - WhatsApp Session ORM Model

SQLAlchemy model for persisting WhatsApp authentication sessions.
Session data is encrypted for security.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, TimestampMixin, UUIDMixin


class WhatsAppSessionModel(Base, UUIDMixin, TimestampMixin):
    """
    WhatsApp session persistence.

    Stores Baileys authentication state to enable session persistence
    across gateway restarts. Session data is encrypted before storage.

    Attributes:
        phone_number: The WhatsApp phone number (normalized, without +)
        session_data: Encrypted Baileys auth state JSON
        connected_at: When the session was first connected
        last_active: Last time the session was active/verified
    """

    __tablename__ = "whatsapp_sessions"

    phone_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        unique=True,
        index=True,
        comment="WhatsApp phone number (normalized format)",
    )

    session_data: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Encrypted Baileys authentication state",
    )

    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        comment="When session was first established",
    )

    last_active: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Last successful connection/heartbeat",
    )

    __table_args__ = (
        Index("ix_whatsapp_sessions_phone_number", "phone_number"),
        Index("ix_whatsapp_sessions_last_active", "last_active"),
    )
