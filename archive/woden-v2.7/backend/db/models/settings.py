"""
Woden Trading Assistant - System Settings ORM Model

SQLAlchemy ORM model for persisted system configuration settings.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import String, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class SystemSettingModel(Base, UUIDMixin, TimestampMixin):
    """
    SQLAlchemy model for system configuration settings.

    Stores key-value configuration pairs with support for:
    - Categorization for organized settings management
    - Sensitive value encryption for API keys and secrets
    - Timestamping for audit trails
    """

    __tablename__ = "system_settings"

    # Setting key (unique identifier using dot notation, e.g., "trading.mode")
    key: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )

    # Setting value (encrypted if is_sensitive=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    # Category for grouping (e.g., "trading", "etrade", "claude")
    category: Mapped[str] = mapped_column(
        String(100), nullable=False, index=True
    )

    # Flag indicating if the value is encrypted
    is_sensitive: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    # Optional description for the setting
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<SystemSettingModel(key={self.key}, category={self.category}, "
            f"is_sensitive={self.is_sensitive})>"
        )
