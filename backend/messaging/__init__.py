"""
Woden Messaging Module

Provides messaging integration for Telegram, WhatsApp, and Discord
through a WebSocket connection to the TypeScript gateway.
"""

from .router import (
    MessageRouter,
    Platform,
    ConnectionStatus,
    PlatformStatus,
    InboundMessage,
    OutboundMessage,
    ConfirmationResponse
)
from .session import (
    SessionManager,
    UserSession,
    NotificationPreferences
)
from .formatters import (
    format_trade_proposal,
    format_execution_result,
    format_position_alert,
    format_system_notification,
    format_portfolio_summary,
    format_position_summary,
    format_confirmation_request,
    format_daily_summary,
    format_market_status,
    format_error_message,
    format_for_platform
)
from .confirmation_handler import ConfirmationRouter
from .alert_service import TelegramAlertService

__all__ = [
    # Router
    "MessageRouter",
    "Platform",
    "ConnectionStatus",
    "PlatformStatus",
    "InboundMessage",
    "OutboundMessage",
    "ConfirmationResponse",

    # Session
    "SessionManager",
    "UserSession",
    "NotificationPreferences",

    # Confirmation handler
    "ConfirmationRouter",
    "TelegramAlertService",

    # Formatters
    "format_trade_proposal",
    "format_execution_result",
    "format_position_alert",
    "format_system_notification",
    "format_portfolio_summary",
    "format_position_summary",
    "format_confirmation_request",
    "format_daily_summary",
    "format_market_status",
    "format_error_message",
    "format_for_platform"
]
