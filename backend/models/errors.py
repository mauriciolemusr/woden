"""
Woden Trading Assistant - Error Types and Catalog

Structured error types for consistent error handling across the system.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, ConfigDict

from .enums import ErrorCategory, RecoveryAction


class WodenError(Exception):
    """Base exception for all Woden errors."""

    def __init__(
        self,
        message: str,
        category: ErrorCategory,
        code: str,
        recoverable: bool = False,
        retry_after: Optional[int] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.category = category
        self.code = code
        self.recoverable = recoverable
        self.retry_after = retry_after
        self.details = details or {}
        self.timestamp = datetime.utcnow()

    def to_dict(self) -> dict[str, Any]:
        """Convert error to dictionary for logging/serialization."""
        return {
            "message": self.message,
            "category": self.category.value,
            "code": self.code,
            "recoverable": self.recoverable,
            "retry_after": self.retry_after,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
        }


# Authentication Errors
class AuthenticationError(WodenError):
    """Error during authentication."""

    def __init__(
        self,
        message: str,
        code: str = "AUTH_FAILED",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.AUTHENTICATION,
            code=code,
            recoverable=True,
            details=details,
        )


class TokenExpiredError(AuthenticationError):
    """OAuth token has expired."""

    def __init__(self, details: Optional[dict[str, Any]] = None):
        super().__init__(
            message="OAuth token has expired. Re-authentication required.",
            code="TOKEN_EXPIRED",
            details=details,
        )


class TokenRefreshError(AuthenticationError):
    """Failed to refresh OAuth token."""

    def __init__(self, details: Optional[dict[str, Any]] = None):
        super().__init__(
            message="Failed to refresh OAuth token.",
            code="TOKEN_REFRESH_FAILED",
            details=details,
        )


# Authorization Errors
class AuthorizationError(WodenError):
    """Error due to insufficient permissions."""

    def __init__(
        self,
        message: str = "Insufficient permissions for this operation.",
        code: str = "UNAUTHORIZED",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.AUTHORIZATION,
            code=code,
            recoverable=False,
            details=details,
        )


# Broker Errors
class BrokerError(WodenError):
    """Error from broker API."""

    def __init__(
        self,
        message: str,
        code: str = "BROKER_ERROR",
        recoverable: bool = False,
        retry_after: Optional[int] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.BROKER,
            code=code,
            recoverable=recoverable,
            retry_after=retry_after,
            details=details,
        )


class OrderRejectedError(BrokerError):
    """Order was rejected by the broker."""

    def __init__(
        self,
        reason: str,
        order_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Order rejected: {reason}",
            code="ORDER_REJECTED",
            recoverable=False,
            details={"reason": reason, "order_id": order_id, **(details or {})},
        )


class InsufficientFundsError(BrokerError):
    """Insufficient funds for the order."""

    def __init__(
        self,
        required: Optional[float] = None,
        available: Optional[float] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message="Insufficient funds for this order.",
            code="INSUFFICIENT_FUNDS",
            recoverable=False,
            details={"required": required, "available": available, **(details or {})},
        )


class PositionLimitError(BrokerError):
    """Position limit exceeded."""

    def __init__(
        self,
        limit: Optional[int] = None,
        current: Optional[int] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message="Position limit exceeded.",
            code="POSITION_LIMIT",
            recoverable=False,
            details={"limit": limit, "current": current, **(details or {})},
        )


# Rate Limit Errors
class RateLimitError(WodenError):
    """Rate limit exceeded."""

    def __init__(
        self,
        retry_after: int = 60,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Rate limit exceeded. Retry after {retry_after} seconds.",
            category=ErrorCategory.RATE_LIMIT,
            code="RATE_LIMIT",
            recoverable=True,
            retry_after=retry_after,
            details=details,
        )


# Network Errors
class NetworkError(WodenError):
    """Network/connection error."""

    def __init__(
        self,
        message: str = "Network error occurred.",
        code: str = "NETWORK_ERROR",
        retry_after: Optional[int] = 5,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.NETWORK,
            code=code,
            recoverable=True,
            retry_after=retry_after,
            details=details,
        )


class ConnectionTimeoutError(NetworkError):
    """Connection timed out."""

    def __init__(self, details: Optional[dict[str, Any]] = None):
        super().__init__(
            message="Connection timed out.",
            code="TIMEOUT",
            retry_after=10,
            details=details,
        )


# Validation Errors
class ValidationError(WodenError):
    """Input validation error."""

    def __init__(
        self,
        message: str,
        field: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.VALIDATION,
            code="VALIDATION_ERROR",
            recoverable=False,
            details={"field": field, **(details or {})},
        )


class InvalidSymbolError(ValidationError):
    """Invalid stock symbol."""

    def __init__(self, symbol: str, details: Optional[dict[str, Any]] = None):
        super().__init__(
            message=f"Invalid symbol: {symbol}",
            field="symbol",
            details={"symbol": symbol, **(details or {})},
        )


class InvalidQuantityError(ValidationError):
    """Invalid quantity."""

    def __init__(
        self,
        quantity: int,
        reason: str = "Quantity must be positive",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Invalid quantity {quantity}: {reason}",
            field="quantity",
            details={"quantity": quantity, "reason": reason, **(details or {})},
        )


# Market Errors
class MarketClosedError(WodenError):
    """Market is closed."""

    def __init__(
        self,
        next_open: Optional[datetime] = None,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message="Market is currently closed.",
            category=ErrorCategory.MARKET_CLOSED,
            code="MARKET_CLOSED",
            recoverable=True,
            details={"next_open": next_open.isoformat() if next_open else None, **(details or {})},
        )


# Internal Errors
class InternalError(WodenError):
    """Internal application error."""

    def __init__(
        self,
        message: str = "An internal error occurred.",
        code: str = "INTERNAL_ERROR",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            category=ErrorCategory.INTERNAL,
            code=code,
            recoverable=False,
            details=details,
        )


class ConfigurationError(InternalError):
    """Configuration error."""

    def __init__(
        self,
        message: str = "Configuration error.",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            code="CONFIG_ERROR",
            details=details,
        )


class StateError(InternalError):
    """Invalid state transition."""

    def __init__(
        self,
        current_state: str,
        attempted_state: str,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Invalid state transition from {current_state} to {attempted_state}",
            code="INVALID_STATE",
            details={
                "current_state": current_state,
                "attempted_state": attempted_state,
                **(details or {}),
            },
        )


# External Service Errors
class ExternalServiceError(WodenError):
    """Error from external service."""

    def __init__(
        self,
        service: str,
        message: str,
        code: str = "EXTERNAL_ERROR",
        recoverable: bool = True,
        retry_after: Optional[int] = 30,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"{service}: {message}",
            category=ErrorCategory.EXTERNAL_SERVICE,
            code=code,
            recoverable=recoverable,
            retry_after=retry_after,
            details={"service": service, **(details or {})},
        )


class ClaudeAPIError(ExternalServiceError):
    """Error from Claude API."""

    def __init__(
        self,
        message: str,
        code: str = "CLAUDE_ERROR",
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            service="Claude API",
            message=message,
            code=code,
            details=details,
        )


class MessagingError(ExternalServiceError):
    """Error from messaging service."""

    def __init__(
        self,
        channel: str,
        message: str,
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(
            service=f"Messaging ({channel})",
            message=message,
            code="MESSAGING_ERROR",
            details={"channel": channel, **(details or {})},
        )


# Error Catalog for lookup
class ErrorInfo(BaseModel):
    """Information about an error type for the catalog."""

    model_config = ConfigDict(frozen=True)

    code: str
    category: ErrorCategory
    message_template: str
    recoverable: bool = False
    recommended_action: RecoveryAction = RecoveryAction.ABORT
    retry_delay_seconds: Optional[int] = None


# Error catalog - lookup table for error codes
ERROR_CATALOG: dict[str, ErrorInfo] = {
    "AUTH_FAILED": ErrorInfo(
        code="AUTH_FAILED",
        category=ErrorCategory.AUTHENTICATION,
        message_template="Authentication failed: {reason}",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=5,
    ),
    "TOKEN_EXPIRED": ErrorInfo(
        code="TOKEN_EXPIRED",
        category=ErrorCategory.AUTHENTICATION,
        message_template="OAuth token has expired",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
    ),
    "TOKEN_REFRESH_FAILED": ErrorInfo(
        code="TOKEN_REFRESH_FAILED",
        category=ErrorCategory.AUTHENTICATION,
        message_template="Failed to refresh OAuth token",
        recoverable=True,
        recommended_action=RecoveryAction.ESCALATE,
    ),
    "UNAUTHORIZED": ErrorInfo(
        code="UNAUTHORIZED",
        category=ErrorCategory.AUTHORIZATION,
        message_template="Insufficient permissions: {reason}",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "BROKER_ERROR": ErrorInfo(
        code="BROKER_ERROR",
        category=ErrorCategory.BROKER,
        message_template="Broker error: {message}",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "ORDER_REJECTED": ErrorInfo(
        code="ORDER_REJECTED",
        category=ErrorCategory.BROKER,
        message_template="Order rejected: {reason}",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "INSUFFICIENT_FUNDS": ErrorInfo(
        code="INSUFFICIENT_FUNDS",
        category=ErrorCategory.INSUFFICIENT_FUNDS,
        message_template="Insufficient funds: required {required}, available {available}",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "POSITION_LIMIT": ErrorInfo(
        code="POSITION_LIMIT",
        category=ErrorCategory.POSITION_LIMIT,
        message_template="Position limit exceeded: {limit} max, {current} current",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "RATE_LIMIT": ErrorInfo(
        code="RATE_LIMIT",
        category=ErrorCategory.RATE_LIMIT,
        message_template="Rate limit exceeded, retry after {retry_after}s",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=60,
    ),
    "NETWORK_ERROR": ErrorInfo(
        code="NETWORK_ERROR",
        category=ErrorCategory.NETWORK,
        message_template="Network error: {message}",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=5,
    ),
    "TIMEOUT": ErrorInfo(
        code="TIMEOUT",
        category=ErrorCategory.TIMEOUT,
        message_template="Request timed out",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=10,
    ),
    "VALIDATION_ERROR": ErrorInfo(
        code="VALIDATION_ERROR",
        category=ErrorCategory.VALIDATION,
        message_template="Validation error: {message}",
        recoverable=False,
        recommended_action=RecoveryAction.ABORT,
    ),
    "MARKET_CLOSED": ErrorInfo(
        code="MARKET_CLOSED",
        category=ErrorCategory.MARKET_CLOSED,
        message_template="Market is closed, opens at {next_open}",
        recoverable=True,
        recommended_action=RecoveryAction.SKIP,
    ),
    "INTERNAL_ERROR": ErrorInfo(
        code="INTERNAL_ERROR",
        category=ErrorCategory.INTERNAL,
        message_template="Internal error: {message}",
        recoverable=False,
        recommended_action=RecoveryAction.ESCALATE,
    ),
    "CLAUDE_ERROR": ErrorInfo(
        code="CLAUDE_ERROR",
        category=ErrorCategory.EXTERNAL_SERVICE,
        message_template="Claude API error: {message}",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=30,
    ),
    "MESSAGING_ERROR": ErrorInfo(
        code="MESSAGING_ERROR",
        category=ErrorCategory.EXTERNAL_SERVICE,
        message_template="Messaging error ({channel}): {message}",
        recoverable=True,
        recommended_action=RecoveryAction.RETRY,
        retry_delay_seconds=10,
    ),
}


def get_error_info(code: str) -> Optional[ErrorInfo]:
    """Look up error info by code."""
    return ERROR_CATALOG.get(code)


def get_recovery_action(error: WodenError) -> RecoveryAction:
    """Determine recommended recovery action for an error."""
    info = get_error_info(error.code)
    if info:
        return info.recommended_action
    # Default based on recoverability
    if error.recoverable:
        return RecoveryAction.RETRY
    return RecoveryAction.ABORT
