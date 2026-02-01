"""
Woden Trading Assistant - Structured Audit Logger

High-level audit logging interface that combines structured logging
with the hash chain for tamper-evident audit trails.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from backend.audit.hash_chain import AuditHashChain, AuditEventType, AuditEntry
from backend.models.enums import OrderStatus, OrderSide, TradingMode

logger = logging.getLogger(__name__)


class LogLevel(str, Enum):
    """Log levels for audit entries."""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class AuditContext:
    """
    Context for audit logging.

    Provides a way to attach common context to a series of audit entries.
    """
    session_id: str | None = None
    user_id: str | None = None
    trading_mode: TradingMode | None = None
    environment: str | None = None  # sandbox, production
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        result = {}
        if self.session_id:
            result["session_id"] = self.session_id
        if self.user_id:
            result["user_id"] = self.user_id
        if self.trading_mode:
            result["trading_mode"] = self.trading_mode.value
        if self.environment:
            result["environment"] = self.environment
        if self.extra:
            result.update(self.extra)
        return result


class StructuredAuditLogger:
    """
    Structured audit logger with hash chain integrity.

    Provides high-level methods for logging trading events,
    automatically creating hash chain entries for tamper evidence.
    """

    def __init__(
        self,
        audit_dir: Path,
        context: AuditContext | None = None,
        also_log_to_console: bool = True,
    ):
        """
        Initialize the audit logger.

        Args:
            audit_dir: Directory for audit files
            context: Default context for all entries
            also_log_to_console: Also log to Python logger
        """
        self._audit_dir = audit_dir
        self._hash_chain = AuditHashChain(audit_dir)
        self._context = context or AuditContext()
        self._also_log_to_console = also_log_to_console
        self._initialized = False

        # Listeners for real-time audit events
        self._listeners: list[Callable[[AuditEntry], None]] = []

    async def initialize(self) -> None:
        """Initialize the audit logger."""
        self._audit_dir.mkdir(parents=True, exist_ok=True)
        await self._hash_chain.initialize()
        self._initialized = True
        logger.info("Structured audit logger initialized")

    async def shutdown(self) -> None:
        """Shutdown the audit logger, flushing pending entries."""
        await self._hash_chain.flush()
        logger.info("Audit logger shut down")

    def set_context(self, context: AuditContext) -> None:
        """Update the audit context."""
        self._context = context

    def add_listener(self, listener: Callable[[AuditEntry], None]) -> None:
        """Add a listener for real-time audit events."""
        self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[AuditEntry], None]) -> None:
        """Remove an audit event listener."""
        if listener in self._listeners:
            self._listeners.remove(listener)

    async def _log(
        self,
        event_type: AuditEventType,
        level: LogLevel,
        message: str,
        data: dict[str, Any] | None = None,
        actor: str = "system",
    ) -> AuditEntry:
        """
        Internal method to create an audit entry.

        Args:
            event_type: Type of event
            level: Log level
            message: Human-readable message
            data: Event data
            actor: Who initiated the event

        Returns:
            The created audit entry
        """
        if not self._initialized:
            raise RuntimeError("Audit logger not initialized")

        # Combine context with event data
        full_data = self._context.to_dict()
        full_data["level"] = level.value
        full_data["message"] = message
        if data:
            full_data.update(data)

        # Create hash chain entry
        entry = await self._hash_chain.append(event_type, full_data, actor)

        # Also log to console if enabled
        if self._also_log_to_console:
            log_method = getattr(logger, level.value, logger.info)
            log_method(f"[AUDIT] {event_type.value}: {message}")

        # Notify listeners
        for listener in self._listeners:
            try:
                listener(entry)
            except Exception as e:
                logger.error(f"Audit listener error: {e}")

        return entry

    # ==================== Trade Lifecycle Events ====================

    async def log_proposal_created(
        self,
        proposal_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        price: Decimal,
        confidence: float,
        strategy: str,
        rationale: str | None = None,
    ) -> AuditEntry:
        """Log trade proposal creation."""
        return await self._log(
            AuditEventType.PROPOSAL_CREATED,
            LogLevel.INFO,
            f"Created {side.value} proposal for {quantity} {symbol} @ ${price}",
            {
                "proposal_id": proposal_id,
                "symbol": symbol,
                "side": side.value,
                "quantity": quantity,
                "price": str(price),
                "confidence": confidence,
                "strategy": strategy,
                "rationale": rationale,
            },
        )

    async def log_proposal_confirmed(
        self,
        proposal_id: str,
        symbol: str,
        confirmed_by: str = "user",
    ) -> AuditEntry:
        """Log trade proposal confirmation."""
        return await self._log(
            AuditEventType.PROPOSAL_CONFIRMED,
            LogLevel.INFO,
            f"Proposal {proposal_id} for {symbol} confirmed",
            {
                "proposal_id": proposal_id,
                "symbol": symbol,
            },
            actor=confirmed_by,
        )

    async def log_proposal_rejected(
        self,
        proposal_id: str,
        symbol: str,
        reason: str | None = None,
        rejected_by: str = "user",
    ) -> AuditEntry:
        """Log trade proposal rejection."""
        return await self._log(
            AuditEventType.PROPOSAL_REJECTED,
            LogLevel.INFO,
            f"Proposal {proposal_id} for {symbol} rejected: {reason or 'No reason given'}",
            {
                "proposal_id": proposal_id,
                "symbol": symbol,
                "reason": reason,
            },
            actor=rejected_by,
        )

    async def log_proposal_expired(
        self,
        proposal_id: str,
        symbol: str,
        expired_after_seconds: int,
    ) -> AuditEntry:
        """Log trade proposal expiration."""
        return await self._log(
            AuditEventType.PROPOSAL_EXPIRED,
            LogLevel.WARNING,
            f"Proposal {proposal_id} for {symbol} expired after {expired_after_seconds}s",
            {
                "proposal_id": proposal_id,
                "symbol": symbol,
                "expired_after_seconds": expired_after_seconds,
            },
        )

    async def log_order_submitted(
        self,
        order_id: str,
        proposal_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        order_type: str,
        price: Decimal | None = None,
    ) -> AuditEntry:
        """Log order submission to broker."""
        return await self._log(
            AuditEventType.ORDER_SUBMITTED,
            LogLevel.INFO,
            f"Submitted {side.value} order for {quantity} {symbol}",
            {
                "order_id": order_id,
                "proposal_id": proposal_id,
                "symbol": symbol,
                "side": side.value,
                "quantity": quantity,
                "order_type": order_type,
                "price": str(price) if price else None,
            },
        )

    async def log_order_filled(
        self,
        order_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        fill_price: Decimal,
        fees: Decimal | None = None,
    ) -> AuditEntry:
        """Log order fill."""
        return await self._log(
            AuditEventType.ORDER_FILLED,
            LogLevel.INFO,
            f"Order {order_id} filled: {side.value} {quantity} {symbol} @ ${fill_price}",
            {
                "order_id": order_id,
                "symbol": symbol,
                "side": side.value,
                "quantity": quantity,
                "fill_price": str(fill_price),
                "fees": str(fees) if fees else None,
            },
        )

    async def log_order_cancelled(
        self,
        order_id: str,
        symbol: str,
        reason: str | None = None,
        cancelled_by: str = "user",
    ) -> AuditEntry:
        """Log order cancellation."""
        return await self._log(
            AuditEventType.ORDER_CANCELLED,
            LogLevel.WARNING,
            f"Order {order_id} for {symbol} cancelled: {reason or 'No reason'}",
            {
                "order_id": order_id,
                "symbol": symbol,
                "reason": reason,
            },
            actor=cancelled_by,
        )

    async def log_order_failed(
        self,
        order_id: str,
        symbol: str,
        error: str,
    ) -> AuditEntry:
        """Log order failure."""
        return await self._log(
            AuditEventType.ORDER_FAILED,
            LogLevel.ERROR,
            f"Order {order_id} for {symbol} failed: {error}",
            {
                "order_id": order_id,
                "symbol": symbol,
                "error": error,
            },
        )

    async def log_position_opened(
        self,
        position_id: str,
        symbol: str,
        side: OrderSide,
        quantity: int,
        entry_price: Decimal,
        stop_loss: Decimal | None = None,
        take_profit: Decimal | None = None,
    ) -> AuditEntry:
        """Log position opening."""
        return await self._log(
            AuditEventType.POSITION_OPENED,
            LogLevel.INFO,
            f"Opened {side.value} position: {quantity} {symbol} @ ${entry_price}",
            {
                "position_id": position_id,
                "symbol": symbol,
                "side": side.value,
                "quantity": quantity,
                "entry_price": str(entry_price),
                "stop_loss": str(stop_loss) if stop_loss else None,
                "take_profit": str(take_profit) if take_profit else None,
            },
        )

    async def log_position_closed(
        self,
        position_id: str,
        symbol: str,
        exit_price: Decimal,
        pnl: Decimal,
        pnl_percent: float,
        reason: str,
    ) -> AuditEntry:
        """Log position closing."""
        level = LogLevel.INFO if pnl >= 0 else LogLevel.WARNING
        return await self._log(
            AuditEventType.POSITION_CLOSED,
            level,
            f"Closed position {position_id}: {symbol} @ ${exit_price}, P&L: ${pnl} ({pnl_percent:.2f}%)",
            {
                "position_id": position_id,
                "symbol": symbol,
                "exit_price": str(exit_price),
                "pnl": str(pnl),
                "pnl_percent": pnl_percent,
                "reason": reason,
            },
        )

    async def log_stop_modified(
        self,
        position_id: str,
        symbol: str,
        old_stop: Decimal,
        new_stop: Decimal,
        reason: str | None = None,
    ) -> AuditEntry:
        """Log stop loss modification."""
        return await self._log(
            AuditEventType.STOP_MODIFIED,
            LogLevel.INFO,
            f"Modified stop for {symbol}: ${old_stop} -> ${new_stop}",
            {
                "position_id": position_id,
                "symbol": symbol,
                "old_stop": str(old_stop),
                "new_stop": str(new_stop),
                "reason": reason,
            },
        )

    async def log_stop_triggered(
        self,
        position_id: str,
        symbol: str,
        stop_price: Decimal,
        trigger_price: Decimal,
    ) -> AuditEntry:
        """Log stop loss trigger."""
        return await self._log(
            AuditEventType.STOP_TRIGGERED,
            LogLevel.WARNING,
            f"Stop triggered for {symbol} @ ${trigger_price} (stop was ${stop_price})",
            {
                "position_id": position_id,
                "symbol": symbol,
                "stop_price": str(stop_price),
                "trigger_price": str(trigger_price),
            },
        )

    # ==================== System Events ====================

    async def log_system_start(
        self,
        version: str,
        trading_mode: TradingMode,
        environment: str,
    ) -> AuditEntry:
        """Log system startup."""
        return await self._log(
            AuditEventType.SYSTEM_START,
            LogLevel.INFO,
            f"Woden started: v{version} in {trading_mode.value} mode ({environment})",
            {
                "version": version,
                "trading_mode": trading_mode.value,
                "environment": environment,
            },
        )

    async def log_system_stop(
        self,
        reason: str = "normal shutdown",
    ) -> AuditEntry:
        """Log system shutdown."""
        return await self._log(
            AuditEventType.SYSTEM_STOP,
            LogLevel.INFO,
            f"Woden stopping: {reason}",
            {
                "reason": reason,
            },
        )

    async def log_config_changed(
        self,
        key: str,
        old_value: Any,
        new_value: Any,
        changed_by: str = "user",
    ) -> AuditEntry:
        """Log configuration change."""
        return await self._log(
            AuditEventType.CONFIG_CHANGED,
            LogLevel.WARNING,
            f"Config changed: {key}",
            {
                "key": key,
                "old_value": str(old_value),
                "new_value": str(new_value),
            },
            actor=changed_by,
        )

    async def log_mode_changed(
        self,
        old_mode: TradingMode,
        new_mode: TradingMode,
        changed_by: str = "user",
    ) -> AuditEntry:
        """Log trading mode change."""
        return await self._log(
            AuditEventType.MODE_CHANGED,
            LogLevel.WARNING,
            f"Trading mode changed: {old_mode.value} -> {new_mode.value}",
            {
                "old_mode": old_mode.value,
                "new_mode": new_mode.value,
            },
            actor=changed_by,
        )

    # ==================== Persona Evolution Events ====================

    async def log_persona_snapshot(
        self,
        snapshot_id: str,
        version: int,
        reason: str,
    ) -> AuditEntry:
        """Log persona snapshot."""
        return await self._log(
            AuditEventType.PERSONA_SNAPSHOT,
            LogLevel.INFO,
            f"Persona snapshot created: v{version} ({reason})",
            {
                "snapshot_id": snapshot_id,
                "version": version,
                "reason": reason,
            },
        )

    async def log_rule_added(
        self,
        rule_id: str,
        rule_text: str,
        rule_type: str,
    ) -> AuditEntry:
        """Log new rule addition."""
        return await self._log(
            AuditEventType.RULE_ADDED,
            LogLevel.INFO,
            f"Rule added: {rule_id}",
            {
                "rule_id": rule_id,
                "rule_text": rule_text,
                "rule_type": rule_type,
            },
        )

    async def log_rule_modified(
        self,
        rule_id: str,
        old_text: str,
        new_text: str,
        reason: str | None = None,
    ) -> AuditEntry:
        """Log rule modification."""
        return await self._log(
            AuditEventType.RULE_MODIFIED,
            LogLevel.WARNING,
            f"Rule modified: {rule_id}",
            {
                "rule_id": rule_id,
                "old_text": old_text,
                "new_text": new_text,
                "reason": reason,
            },
        )

    async def log_rule_removed(
        self,
        rule_id: str,
        rule_text: str,
        reason: str | None = None,
    ) -> AuditEntry:
        """Log rule removal."""
        return await self._log(
            AuditEventType.RULE_REMOVED,
            LogLevel.WARNING,
            f"Rule removed: {rule_id}",
            {
                "rule_id": rule_id,
                "rule_text": rule_text,
                "reason": reason,
            },
        )

    async def log_reflection_completed(
        self,
        reflection_id: str,
        reflection_type: str,
        insights_count: int,
        changes_proposed: int,
    ) -> AuditEntry:
        """Log reflection completion."""
        return await self._log(
            AuditEventType.REFLECTION_COMPLETED,
            LogLevel.INFO,
            f"Reflection completed: {reflection_type} with {insights_count} insights",
            {
                "reflection_id": reflection_id,
                "reflection_type": reflection_type,
                "insights_count": insights_count,
                "changes_proposed": changes_proposed,
            },
        )

    # ==================== Authentication Events ====================

    async def log_broker_connected(
        self,
        broker: str,
        account_id: str | None = None,
    ) -> AuditEntry:
        """Log broker connection."""
        return await self._log(
            AuditEventType.BROKER_CONNECTED,
            LogLevel.INFO,
            f"Connected to broker: {broker}",
            {
                "broker": broker,
                "account_id": account_id,
            },
        )

    async def log_broker_disconnected(
        self,
        broker: str,
        reason: str | None = None,
    ) -> AuditEntry:
        """Log broker disconnection."""
        return await self._log(
            AuditEventType.BROKER_DISCONNECTED,
            LogLevel.WARNING,
            f"Disconnected from broker: {broker}",
            {
                "broker": broker,
                "reason": reason,
            },
        )

    async def log_auth_token_refreshed(
        self,
        broker: str,
    ) -> AuditEntry:
        """Log auth token refresh."""
        return await self._log(
            AuditEventType.AUTH_TOKEN_REFRESHED,
            LogLevel.DEBUG,
            f"Auth token refreshed for {broker}",
            {
                "broker": broker,
            },
        )

    # ==================== Error Events ====================

    async def log_error(
        self,
        error_type: str,
        message: str,
        details: dict[str, Any] | None = None,
        stack_trace: str | None = None,
    ) -> AuditEntry:
        """Log an error."""
        return await self._log(
            AuditEventType.ERROR_OCCURRED,
            LogLevel.ERROR,
            f"{error_type}: {message}",
            {
                "error_type": error_type,
                "details": details,
                "stack_trace": stack_trace,
            },
        )

    async def log_guardrail_triggered(
        self,
        guardrail: str,
        reason: str,
        action_blocked: str,
        context: dict[str, Any] | None = None,
    ) -> AuditEntry:
        """Log guardrail trigger."""
        return await self._log(
            AuditEventType.GUARDRAIL_TRIGGERED,
            LogLevel.WARNING,
            f"Guardrail triggered: {guardrail} - blocked: {action_blocked}",
            {
                "guardrail": guardrail,
                "reason": reason,
                "action_blocked": action_blocked,
                "context": context,
            },
        )

    # ==================== Query Methods ====================

    async def get_entries(self, **kwargs) -> list[AuditEntry]:
        """Query audit entries. See AuditHashChain.get_entries for parameters."""
        return await self._hash_chain.get_entries(**kwargs)

    async def get_latest_entries(self, count: int = 50) -> list[AuditEntry]:
        """Get the most recent audit entries."""
        return await self._hash_chain.get_latest_entries(count)

    async def get_entries_for_trade(self, trade_id: str) -> list[AuditEntry]:
        """Get all audit entries for a specific trade."""
        return await self._hash_chain.get_entries_for_trade(trade_id)

    async def verify_integrity(self) -> tuple[bool, list[str]]:
        """Verify the integrity of the audit chain."""
        return await self._hash_chain.verify_chain()

    async def get_summary(self) -> dict:
        """Get audit chain summary."""
        return await self._hash_chain.get_chain_summary()

    async def flush(self) -> None:
        """Flush pending audit entries to disk."""
        await self._hash_chain.flush()


# Singleton instance
_audit_logger: StructuredAuditLogger | None = None


def get_audit_logger() -> StructuredAuditLogger:
    """
    Get the global audit logger instance.

    Returns:
        The singleton StructuredAuditLogger instance

    Raises:
        RuntimeError: If logger hasn't been created
    """
    global _audit_logger
    if _audit_logger is None:
        raise RuntimeError(
            "Audit logger not created. Call create_audit_logger() first."
        )
    return _audit_logger


def create_audit_logger(
    audit_dir: Path,
    context: AuditContext | None = None,
    also_log_to_console: bool = True,
) -> StructuredAuditLogger:
    """
    Create or get the global audit logger instance.

    Args:
        audit_dir: Directory for audit files
        context: Default context
        also_log_to_console: Also log to Python logger

    Returns:
        The StructuredAuditLogger instance
    """
    global _audit_logger
    if _audit_logger is None:
        _audit_logger = StructuredAuditLogger(
            audit_dir, context, also_log_to_console
        )
    return _audit_logger


async def reset_audit_logger() -> None:
    """
    Reset the global audit logger (for testing).
    """
    global _audit_logger
    if _audit_logger is not None:
        await _audit_logger.shutdown()
        _audit_logger = None
