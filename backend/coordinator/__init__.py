"""
Woden Trading Assistant - Coordinator Package

This package provides orchestration and coordination services:
- scheduler: Cron-based task scheduling
- trigger: Opportunity detection and triggers
- recovery: Crash recovery and state restoration
- error_recovery: Error handling and retry logic
"""

from backend.coordinator.scheduler import (
    WodenScheduler,
    get_scheduler,
    shutdown_scheduler,
)
from backend.coordinator.trigger import (
    TriggerManager,
    TriggerEvent,
    TriggerCondition,
    PriceAlert,
    IndicatorAlert,
    get_trigger_manager,
    shutdown_trigger_manager,
)
from backend.coordinator.recovery import (
    RecoveryManager,
    RecoveryState,
    get_recovery_manager,
    perform_startup_recovery,
)
from backend.coordinator.error_recovery import (
    ErrorRecoveryManager,
    CircuitBreaker,
    RetryConfig,
    RetryStrategy,
    get_error_recovery_manager,
    with_retry,
)

__all__ = [
    # Scheduler
    "WodenScheduler",
    "get_scheduler",
    "shutdown_scheduler",
    # Triggers
    "TriggerManager",
    "TriggerEvent",
    "TriggerCondition",
    "PriceAlert",
    "IndicatorAlert",
    "get_trigger_manager",
    "shutdown_trigger_manager",
    # Recovery
    "RecoveryManager",
    "RecoveryState",
    "get_recovery_manager",
    "perform_startup_recovery",
    # Error Recovery
    "ErrorRecoveryManager",
    "CircuitBreaker",
    "RetryConfig",
    "RetryStrategy",
    "get_error_recovery_manager",
    "with_retry",
]
