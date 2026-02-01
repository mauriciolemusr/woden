"""
Woden Trading Assistant - Notification Preferences ORM Model

SQLAlchemy model for storing user notification channel preferences.
"""

from datetime import time
from typing import Optional

from sqlalchemy import Boolean, String, Time
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base, UUIDMixin, TimestampMixin


class NotificationPreferencesModel(Base, UUIDMixin, TimestampMixin):
    """
    User notification preferences.

    Stores channel enabled flags, quiet hours configuration,
    and per-channel settings for WhatsApp, Discord, and Telegram.
    """

    __tablename__ = "notification_preferences"

    # Channel enabled flags
    whatsapp_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="Enable WhatsApp notifications",
    )

    discord_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="Enable Discord notifications",
    )

    telegram_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="Enable Telegram notifications",
    )

    # Quiet hours configuration
    quiet_hours_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="Enable quiet hours (no notifications during this period)",
    )

    quiet_hours_start: Mapped[Optional[time]] = mapped_column(
        Time,
        nullable=True,
        comment="Quiet hours start time (e.g., 22:00)",
    )

    quiet_hours_end: Mapped[Optional[time]] = mapped_column(
        Time,
        nullable=True,
        comment="Quiet hours end time (e.g., 07:00)",
    )

    # Per-channel settings stored as JSONB for flexibility
    # Example: {"phone_number": "+1234567890", "priority": "high"}
    whatsapp_settings: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
        default=dict,
        comment="WhatsApp-specific settings (phone number, etc.)",
    )

    discord_settings: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
        default=dict,
        comment="Discord-specific settings (channel ID, webhook URL, etc.)",
    )

    telegram_settings: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
        default=dict,
        comment="Telegram-specific settings (chat ID, etc.)",
    )

    # Notification type preferences
    notify_proposals: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Send notifications for new trade proposals",
    )

    notify_fills: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Send notifications for order fills",
    )

    notify_stop_triggers: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Send notifications for stop loss/take profit triggers",
    )

    notify_daily_summary: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        comment="Send daily trading summary notifications",
    )

    def __repr__(self) -> str:
        channels = []
        if self.whatsapp_enabled:
            channels.append("whatsapp")
        if self.discord_enabled:
            channels.append("discord")
        if self.telegram_enabled:
            channels.append("telegram")
        return (
            f"<NotificationPreferencesModel(id={self.id}, "
            f"channels=[{', '.join(channels)}], "
            f"quiet_hours={self.quiet_hours_enabled})>"
        )

    def is_channel_enabled(self, channel: str) -> bool:
        """Check if a specific channel is enabled."""
        channel_map = {
            "whatsapp": self.whatsapp_enabled,
            "discord": self.discord_enabled,
            "telegram": self.telegram_enabled,
        }
        return channel_map.get(channel.lower(), False)

    def get_enabled_channels(self) -> list[str]:
        """Get list of enabled notification channels."""
        channels = []
        if self.whatsapp_enabled:
            channels.append("whatsapp")
        if self.discord_enabled:
            channels.append("discord")
        if self.telegram_enabled:
            channels.append("telegram")
        return channels
