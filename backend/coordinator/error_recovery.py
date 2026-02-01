"""
Woden Trading Assistant - Error Recovery System

This module implements intelligent error handling and recovery:
- Categorize errors and determine retry strategies
- Implement exponential backoff for transient failures
- Circuit breaker pattern for persistent failures
- Error escalation and alerting
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Coroutine, Optional, TypeVar
from zoneinfo import ZoneInfo

from backend.models.enums import ErrorCategory

logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

T = TypeVar("T")


class RetryStrategy(str, Enum):
    """Retry strategies for different error types."""
    NONE = "none"  # Do not retry
    IMMEDIATE = "immediate"  # Retry immediately
    LINEAR_BACKOFF = "linear_backoff"  # Wait N*delay between retries
    EXPONENTIAL_BACKOFF = "exponential_backoff"  # Wait 2^N*delay between retries
    FIXED_DELAY = "fixed_delay"  # Wait fixed delay between retries


class CircuitState(str, Enum):
    """Circuit breaker states."""
    CLOSED = "closed"  # Normal operation
    OPEN = "open"  # Failing, reject requests
    HALF_OPEN = "half_open"  # Testing if service recovered


@dataclass
class ErrorInfo:
    """Information about an error occurrence."""
    error_type: str
    category: ErrorCategory
    message: str
    timestamp: datetime
    context: dict[str, Any] = field(default_factory=dict)
    recoverable: bool = True
    retry_count: int = 0


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF
    max_retries: int = 3
    base_delay: float = 1.0  # seconds
    max_delay: float = 60.0  # seconds
    jitter: float = 0.1  # Random jitter factor (0-1)


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker."""
    failure_threshold: int = 5  # Failures before opening circuit
    success_threshold: int = 2  # Successes in half-open to close
    timeout: float = 30.0  # Seconds before trying half-open
    half_open_max_calls: int = 3  # Max calls in half-open state


# Default retry configurations by error category
DEFAULT_RETRY_CONFIGS: dict[ErrorCategory, RetryConfig] = {
    ErrorCategory.NETWORK: RetryConfig(
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        max_retries=5,
        base_delay=1.0,
        max_delay=30.0,
    ),
    ErrorCategory.RATE_LIMIT: RetryConfig(
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        max_retries=3,
        base_delay=5.0,
        max_delay=120.0,
    ),
    ErrorCategory.TIMEOUT: RetryConfig(
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        max_retries=3,
        base_delay=2.0,
        max_delay=30.0,
    ),
    ErrorCategory.AUTHENTICATION: RetryConfig(
        strategy=RetryStrategy.NONE,  # Don't retry auth errors
        max_retries=0,
    ),
    ErrorCategory.AUTHORIZATION: RetryConfig(
        strategy=RetryStrategy.NONE,  # Don't retry auth errors
        max_retries=0,
    ),
    ErrorCategory.VALIDATION: RetryConfig(
        strategy=RetryStrategy.NONE,  # Don't retry validation errors
        max_retries=0,
    ),
    ErrorCategory.BROKER: RetryConfig(
        strategy=RetryStrategy.EXPONENTIAL_BACKOFF,
        max_retries=3,
        base_delay=2.0,
        max_delay=60.0,
    ),
    ErrorCategory.INTERNAL: RetryConfig(
        strategy=RetryStrategy.FIXED_DELAY,
        max_retries=2,
        base_delay=5.0,
    ),
}


class CircuitBreaker:
    """
    Circuit breaker implementation for fault tolerance.

    Prevents cascading failures by stopping requests to failing services.
    """

    def __init__(self, name: str, config: Optional[CircuitBreakerConfig] = None):
        self.name = name
        self.config = config or CircuitBreakerConfig()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: Optional[datetime] = None
        self._half_open_calls = 0

    @property
    def state(self) -> CircuitState:
        """Get current circuit state, checking for timeout transition."""
        if self._state == CircuitState.OPEN:
            if self._last_failure_time:
                time_since_failure = (datetime.now(ET) - self._last_failure_time).total_seconds()
                if time_since_failure >= self.config.timeout:
                    self._transition_to_half_open()
        return self._state

    def _transition_to_half_open(self) -> None:
        """Transition to half-open state."""
        logger.info(f"Circuit '{self.name}' transitioning to half-open")
        self._state = CircuitState.HALF_OPEN
        self._half_open_calls = 0
        self._success_count = 0

    def _transition_to_open(self) -> None:
        """Transition to open state."""
        logger.warning(f"Circuit '{self.name}' OPEN - failures: {self._failure_count}")
        self._state = CircuitState.OPEN
        self._last_failure_time = datetime.now(ET)

    def _transition_to_closed(self) -> None:
        """Transition to closed state."""
        logger.info(f"Circuit '{self.name}' closed - service recovered")
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0

    def can_execute(self) -> bool:
        """Check if request can be executed."""
        state = self.state  # This may trigger state transition

        if state == CircuitState.CLOSED:
            return True
        elif state == CircuitState.OPEN:
            return False
        else:  # HALF_OPEN
            if self._half_open_calls < self.config.half_open_max_calls:
                self._half_open_calls += 1
                return True
            return False

    def record_success(self) -> None:
        """Record a successful call."""
        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self.config.success_threshold:
                self._transition_to_closed()
        elif self._state == CircuitState.CLOSED:
            # Reset failure count on success
            self._failure_count = 0

    def record_failure(self) -> None:
        """Record a failed call."""
        self._failure_count += 1
        self._last_failure_time = datetime.now(ET)

        if self._state == CircuitState.HALF_OPEN:
            self._transition_to_open()
        elif self._state == CircuitState.CLOSED:
            if self._failure_count >= self.config.failure_threshold:
                self._transition_to_open()

    def reset(self) -> None:
        """Reset the circuit breaker to closed state."""
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = None
        self._half_open_calls = 0
        logger.info(f"Circuit '{self.name}' manually reset")

    def get_status(self) -> dict[str, Any]:
        """Get circuit breaker status."""
        return {
            "name": self.name,
            "state": self.state.value,
            "failure_count": self._failure_count,
            "success_count": self._success_count,
            "last_failure": self._last_failure_time.isoformat() if self._last_failure_time else None,
        }


class ErrorRecoveryManager:
    """
    Manages error handling and recovery across the system.

    Features:
    - Error categorization and logging
    - Retry with configurable strategies
    - Circuit breakers for external services
    - Error escalation
    """

    def __init__(self):
        self._circuit_breakers: dict[str, CircuitBreaker] = {}
        self._error_history: list[ErrorInfo] = []
        self._max_history = 1000

        # Alert callback for critical errors
        self._on_critical_error: Optional[
            Callable[[ErrorInfo], Coroutine[Any, Any, None]]
        ] = None

    def set_critical_error_handler(
        self, handler: Callable[[ErrorInfo], Coroutine[Any, Any, None]]
    ) -> None:
        """Set handler for critical error alerts."""
        self._on_critical_error = handler

    def get_or_create_circuit_breaker(
        self, name: str, config: Optional[CircuitBreakerConfig] = None
    ) -> CircuitBreaker:
        """Get or create a circuit breaker."""
        if name not in self._circuit_breakers:
            self._circuit_breakers[name] = CircuitBreaker(name, config)
        return self._circuit_breakers[name]

    def categorize_error(self, error: Exception) -> ErrorCategory:
        """Categorize an exception into an error category."""
        error_type = type(error).__name__
        error_msg = str(error).lower()

        # Network errors
        if any(x in error_type.lower() for x in ["connection", "timeout", "network"]):
            return ErrorCategory.NETWORK

        if "timeout" in error_msg:
            return ErrorCategory.TIMEOUT

        # Rate limiting
        if "rate limit" in error_msg or "too many requests" in error_msg:
            return ErrorCategory.RATE_LIMIT

        # Authentication
        if any(x in error_msg for x in ["unauthorized", "authentication", "invalid token"]):
            return ErrorCategory.AUTHENTICATION

        if any(x in error_msg for x in ["forbidden", "permission", "access denied"]):
            return ErrorCategory.AUTHORIZATION

        # Validation
        if any(x in error_msg for x in ["validation", "invalid", "required"]):
            return ErrorCategory.VALIDATION

        # Broker-specific errors
        if any(x in error_msg for x in ["broker", "etrade", "order"]):
            return ErrorCategory.BROKER

        return ErrorCategory.INTERNAL

    def is_recoverable(self, category: ErrorCategory) -> bool:
        """Determine if an error category is recoverable."""
        non_recoverable = {
            ErrorCategory.AUTHENTICATION,
            ErrorCategory.AUTHORIZATION,
            ErrorCategory.VALIDATION,
        }
        return category not in non_recoverable

    def get_retry_config(self, category: ErrorCategory) -> RetryConfig:
        """Get retry configuration for an error category."""
        return DEFAULT_RETRY_CONFIGS.get(category, RetryConfig())

    def calculate_delay(self, config: RetryConfig, attempt: int) -> float:
        """Calculate delay for retry attempt."""
        import random

        if config.strategy == RetryStrategy.NONE:
            return 0.0
        elif config.strategy == RetryStrategy.IMMEDIATE:
            return 0.0
        elif config.strategy == RetryStrategy.FIXED_DELAY:
            delay = config.base_delay
        elif config.strategy == RetryStrategy.LINEAR_BACKOFF:
            delay = config.base_delay * (attempt + 1)
        elif config.strategy == RetryStrategy.EXPONENTIAL_BACKOFF:
            delay = config.base_delay * (2 ** attempt)
        else:
            delay = config.base_delay

        # Apply jitter
        if config.jitter > 0:
            jitter_range = delay * config.jitter
            delay += random.uniform(-jitter_range, jitter_range)

        # Cap at max delay
        return min(delay, config.max_delay)

    def record_error(self, error: Exception, context: Optional[dict[str, Any]] = None) -> ErrorInfo:
        """Record an error occurrence."""
        category = self.categorize_error(error)

        error_info = ErrorInfo(
            error_type=type(error).__name__,
            category=category,
            message=str(error),
            timestamp=datetime.now(ET),
            context=context or {},
            recoverable=self.is_recoverable(category),
        )

        self._error_history.append(error_info)

        # Trim history if needed
        if len(self._error_history) > self._max_history:
            self._error_history = self._error_history[-self._max_history:]

        return error_info

    async def execute_with_retry(
        self,
        func: Callable[..., Coroutine[Any, Any, T]],
        *args: Any,
        circuit_breaker_name: Optional[str] = None,
        retry_config: Optional[RetryConfig] = None,
        context: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> T:
        """
        Execute a function with retry logic and optional circuit breaker.

        Args:
            func: Async function to execute
            *args: Positional arguments for func
            circuit_breaker_name: Name of circuit breaker to use
            retry_config: Override retry configuration
            context: Context for error logging
            **kwargs: Keyword arguments for func

        Returns:
            Result of func

        Raises:
            Exception: If all retries fail
        """
        circuit_breaker = None
        if circuit_breaker_name:
            circuit_breaker = self.get_or_create_circuit_breaker(circuit_breaker_name)

            if not circuit_breaker.can_execute():
                raise Exception(
                    f"Circuit breaker '{circuit_breaker_name}' is open - request rejected"
                )

        config = retry_config or RetryConfig()
        last_error: Optional[Exception] = None

        for attempt in range(config.max_retries + 1):
            try:
                result = await func(*args, **kwargs)

                # Record success with circuit breaker
                if circuit_breaker:
                    circuit_breaker.record_success()

                return result

            except Exception as e:
                last_error = e
                error_info = self.record_error(e, context)

                # Update retry config based on error category if not overridden
                if retry_config is None:
                    config = self.get_retry_config(error_info.category)

                # Check if we should retry
                if not error_info.recoverable:
                    logger.warning(f"Non-recoverable error: {error_info.category.value} - {e}")
                    break

                if attempt >= config.max_retries:
                    logger.error(f"Max retries ({config.max_retries}) exceeded for: {e}")
                    break

                # Calculate and apply delay
                delay = self.calculate_delay(config, attempt)
                logger.info(
                    f"Retry {attempt + 1}/{config.max_retries} after {delay:.2f}s: {e}"
                )
                await asyncio.sleep(delay)

                # Record failure with circuit breaker
                if circuit_breaker:
                    circuit_breaker.record_failure()

        # All retries failed
        if circuit_breaker:
            circuit_breaker.record_failure()

        # Escalate critical errors
        if last_error and self._on_critical_error:
            error_info = ErrorInfo(
                error_type=type(last_error).__name__,
                category=self.categorize_error(last_error),
                message=str(last_error),
                timestamp=datetime.now(ET),
                context=context or {},
                recoverable=False,
                retry_count=config.max_retries + 1,
            )
            try:
                await self._on_critical_error(error_info)
            except Exception as alert_error:
                logger.error(f"Failed to send critical error alert: {alert_error}")

        raise last_error

    def get_error_summary(self, since: Optional[datetime] = None) -> dict[str, Any]:
        """Get summary of errors since a given time."""
        if since is None:
            since = datetime.now(ET) - timedelta(hours=24)

        recent_errors = [e for e in self._error_history if e.timestamp >= since]

        by_category: dict[str, int] = {}
        by_type: dict[str, int] = {}

        for error in recent_errors:
            by_category[error.category.value] = by_category.get(error.category.value, 0) + 1
            by_type[error.error_type] = by_type.get(error.error_type, 0) + 1

        return {
            "total": len(recent_errors),
            "since": since.isoformat(),
            "by_category": by_category,
            "by_type": by_type,
            "circuit_breakers": {
                name: cb.get_status()
                for name, cb in self._circuit_breakers.items()
            },
        }

    def get_circuit_breaker_status(self) -> dict[str, dict[str, Any]]:
        """Get status of all circuit breakers."""
        return {
            name: cb.get_status()
            for name, cb in self._circuit_breakers.items()
        }

    def reset_circuit_breaker(self, name: str) -> bool:
        """Reset a circuit breaker."""
        if name in self._circuit_breakers:
            self._circuit_breakers[name].reset()
            return True
        return False

    def clear_error_history(self) -> None:
        """Clear error history."""
        self._error_history.clear()
        logger.info("Error history cleared")


# Global error recovery manager instance
_error_recovery_manager: Optional[ErrorRecoveryManager] = None


def get_error_recovery_manager() -> ErrorRecoveryManager:
    """Get or create the global error recovery manager instance."""
    global _error_recovery_manager
    if _error_recovery_manager is None:
        _error_recovery_manager = ErrorRecoveryManager()
    return _error_recovery_manager


async def with_retry(
    func: Callable[..., Coroutine[Any, Any, T]],
    *args: Any,
    circuit_breaker_name: Optional[str] = None,
    **kwargs: Any,
) -> T:
    """Convenience function for executing with retry."""
    manager = get_error_recovery_manager()
    return await manager.execute_with_retry(
        func, *args, circuit_breaker_name=circuit_breaker_name, **kwargs
    )
