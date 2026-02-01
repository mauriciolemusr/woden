"""
Woden Trading Assistant - Log Router API

REST API endpoints for log retrieval and filtering.
"""
from datetime import datetime, timedelta
from typing import Any, Optional
from enum import Enum
import logging

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/logs", tags=["logs"])


class LogLevel(str, Enum):
    """Log levels for filtering."""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class LogCategory(str, Enum):
    """Log categories for filtering."""
    SYSTEM = "system"
    TRADING = "trading"
    BROKER = "broker"
    AI = "ai"
    PERSONA = "persona"
    MESSAGING = "messaging"
    AUDIT = "audit"
    ALL = "all"


class LogEntryResponse(BaseModel):
    """A single log entry."""
    id: str
    timestamp: datetime
    level: str
    category: str
    message: str
    source: Optional[str] = None
    details: Optional[dict[str, Any]] = None
    trade_id: Optional[str] = None
    proposal_id: Optional[str] = None


class LogListResponse(BaseModel):
    """Response containing list of log entries."""
    logs: list[LogEntryResponse]
    total: int
    has_more: bool
    next_offset: Optional[int] = None


class LogSummaryResponse(BaseModel):
    """Summary of log counts by level."""
    total: int
    debug: int
    info: int
    warning: int
    error: int
    critical: int
    categories: dict[str, int]


class LogEntry:
    """Internal log entry representation."""
    def __init__(
        self,
        id: str,
        timestamp: datetime,
        level: str,
        category: str,
        message: str,
        source: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        trade_id: Optional[str] = None,
        proposal_id: Optional[str] = None,
    ):
        self.id = id
        self.timestamp = timestamp
        self.level = level
        self.category = category
        self.message = message
        self.source = source
        self.details = details
        self.trade_id = trade_id
        self.proposal_id = proposal_id


class LogProvider:
    """
    Log provider that aggregates logs from various sources.

    In a full implementation, this would integrate with:
    - Python logging handlers
    - Audit hash chain
    - File-based logs
    """

    def __init__(self):
        self._logs: list[LogEntry] = []

    async def get_logs(
        self,
        level: Optional[LogLevel] = None,
        category: Optional[LogCategory] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[LogEntry], int]:
        """
        Get logs with optional filtering.

        Returns tuple of (logs, total_count).
        """
        # In production, this would query actual log sources
        # For now, try to get logs from the audit logger if available
        try:
            from backend.audit.logger import get_audit_logger
            audit_logger = get_audit_logger()
            audit_entries = await audit_logger.get_latest_entries(count=500)

            # Convert audit entries to log entries
            self._logs = []
            for entry in audit_entries:
                log_entry = LogEntry(
                    id=entry.hash[:12] if hasattr(entry, 'hash') else str(entry.sequence_number),
                    timestamp=entry.timestamp,
                    level=entry.data.get("level", "info") if hasattr(entry, 'data') else "info",
                    category=self._map_event_type_to_category(entry.event_type.value if hasattr(entry.event_type, 'value') else str(entry.event_type)),
                    message=entry.data.get("message", str(entry.event_type)) if hasattr(entry, 'data') else str(entry.event_type),
                    source=entry.actor if hasattr(entry, 'actor') else None,
                    details=entry.data if hasattr(entry, 'data') else None,
                    trade_id=entry.data.get("trade_id") if hasattr(entry, 'data') else None,
                    proposal_id=entry.data.get("proposal_id") if hasattr(entry, 'data') else None,
                )
                self._logs.append(log_entry)
        except (RuntimeError, ImportError):
            # Audit logger not initialized - return empty or sample data
            pass

        # Apply filters
        filtered = self._logs

        if level:
            filtered = [l for l in filtered if l.level.lower() == level.value]

        if category and category != LogCategory.ALL:
            filtered = [l for l in filtered if l.category.lower() == category.value]

        if start_time:
            filtered = [l for l in filtered if l.timestamp >= start_time]

        if end_time:
            filtered = [l for l in filtered if l.timestamp <= end_time]

        if search:
            search_lower = search.lower()
            filtered = [
                l for l in filtered
                if search_lower in l.message.lower()
                or (l.source and search_lower in l.source.lower())
            ]

        # Sort by timestamp descending
        filtered.sort(key=lambda l: l.timestamp, reverse=True)

        total = len(filtered)

        # Apply pagination
        paginated = filtered[offset:offset + limit]

        return paginated, total

    def _map_event_type_to_category(self, event_type: str) -> str:
        """Map audit event types to log categories."""
        event_type_lower = event_type.lower()

        if "proposal" in event_type_lower or "order" in event_type_lower or "position" in event_type_lower:
            return "trading"
        elif "broker" in event_type_lower or "auth" in event_type_lower:
            return "broker"
        elif "persona" in event_type_lower or "rule" in event_type_lower or "reflection" in event_type_lower:
            return "persona"
        elif "system" in event_type_lower or "config" in event_type_lower or "mode" in event_type_lower:
            return "system"
        elif "error" in event_type_lower or "guardrail" in event_type_lower:
            return "audit"
        else:
            return "system"

    async def get_summary(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Get summary of log counts."""
        logs, _ = await self.get_logs(start_time=start_time, end_time=end_time, limit=10000)

        summary = {
            "total": len(logs),
            "debug": 0,
            "info": 0,
            "warning": 0,
            "error": 0,
            "critical": 0,
            "categories": {},
        }

        for log in logs:
            level = log.level.lower()
            if level in summary:
                summary[level] += 1

            cat = log.category.lower()
            summary["categories"][cat] = summary["categories"].get(cat, 0) + 1

        return summary


# Singleton log provider
_log_provider: Optional[LogProvider] = None


def get_log_provider() -> LogProvider:
    """Get the log provider instance."""
    global _log_provider
    if _log_provider is None:
        _log_provider = LogProvider()
    return _log_provider


# Endpoints
@router.get("", response_model=LogListResponse)
async def get_logs(
    level: Optional[LogLevel] = Query(None, description="Filter by log level"),
    category: Optional[LogCategory] = Query(None, description="Filter by category"),
    start_time: Optional[datetime] = Query(None, description="Start of time range (ISO format)"),
    end_time: Optional[datetime] = Query(None, description="End of time range (ISO format)"),
    search: Optional[str] = Query(None, description="Search text in message/source"),
    limit: int = Query(100, ge=1, le=500, description="Maximum entries to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    log_provider: LogProvider = Depends(get_log_provider),
):
    """
    Get log entries with optional filtering.

    Supports filtering by level, category, time range, and text search.
    Results are sorted by timestamp (newest first).
    """
    logs, total = await log_provider.get_logs(
        level=level,
        category=category,
        start_time=start_time,
        end_time=end_time,
        search=search,
        limit=limit,
        offset=offset,
    )

    has_more = (offset + len(logs)) < total
    next_offset = offset + limit if has_more else None

    return LogListResponse(
        logs=[
            LogEntryResponse(
                id=l.id,
                timestamp=l.timestamp,
                level=l.level,
                category=l.category,
                message=l.message,
                source=l.source,
                details=l.details,
                trade_id=l.trade_id,
                proposal_id=l.proposal_id,
            )
            for l in logs
        ],
        total=total,
        has_more=has_more,
        next_offset=next_offset,
    )


@router.get("/summary", response_model=LogSummaryResponse)
async def get_log_summary(
    start_time: Optional[datetime] = Query(None, description="Start of time range"),
    end_time: Optional[datetime] = Query(None, description="End of time range"),
    log_provider: LogProvider = Depends(get_log_provider),
):
    """
    Get summary of log counts by level and category.
    """
    summary = await log_provider.get_summary(start_time=start_time, end_time=end_time)

    return LogSummaryResponse(
        total=summary["total"],
        debug=summary["debug"],
        info=summary["info"],
        warning=summary["warning"],
        error=summary["error"],
        critical=summary["critical"],
        categories=summary["categories"],
    )


@router.get("/recent", response_model=LogListResponse)
async def get_recent_logs(
    minutes: int = Query(60, ge=1, le=1440, description="Minutes to look back"),
    level: Optional[LogLevel] = Query(None, description="Minimum log level"),
    limit: int = Query(100, ge=1, le=500),
    log_provider: LogProvider = Depends(get_log_provider),
):
    """
    Get recent log entries from the last N minutes.
    """
    start_time = datetime.utcnow() - timedelta(minutes=minutes)

    logs, total = await log_provider.get_logs(
        level=level,
        start_time=start_time,
        limit=limit,
    )

    return LogListResponse(
        logs=[
            LogEntryResponse(
                id=l.id,
                timestamp=l.timestamp,
                level=l.level,
                category=l.category,
                message=l.message,
                source=l.source,
                details=l.details,
                trade_id=l.trade_id,
                proposal_id=l.proposal_id,
            )
            for l in logs
        ],
        total=total,
        has_more=False,
        next_offset=None,
    )


@router.get("/errors", response_model=LogListResponse)
async def get_error_logs(
    hours: int = Query(24, ge=1, le=168, description="Hours to look back"),
    limit: int = Query(50, ge=1, le=200),
    log_provider: LogProvider = Depends(get_log_provider),
):
    """
    Get error and critical logs from the last N hours.
    """
    start_time = datetime.utcnow() - timedelta(hours=hours)

    # Get both ERROR and CRITICAL levels
    error_logs, _ = await log_provider.get_logs(
        level=LogLevel.ERROR,
        start_time=start_time,
        limit=limit * 2,  # Get more to combine
    )

    critical_logs, _ = await log_provider.get_logs(
        level=LogLevel.CRITICAL,
        start_time=start_time,
        limit=limit,
    )

    # Combine and sort
    all_logs = error_logs + critical_logs
    all_logs.sort(key=lambda l: l.timestamp, reverse=True)
    all_logs = all_logs[:limit]

    return LogListResponse(
        logs=[
            LogEntryResponse(
                id=l.id,
                timestamp=l.timestamp,
                level=l.level,
                category=l.category,
                message=l.message,
                source=l.source,
                details=l.details,
                trade_id=l.trade_id,
                proposal_id=l.proposal_id,
            )
            for l in all_logs
        ],
        total=len(all_logs),
        has_more=False,
        next_offset=None,
    )


@router.get("/trade/{trade_id}", response_model=LogListResponse)
async def get_logs_for_trade(
    trade_id: str,
    limit: int = Query(100, ge=1, le=500),
    log_provider: LogProvider = Depends(get_log_provider),
):
    """
    Get all log entries related to a specific trade.
    """
    # Get all logs and filter by trade_id
    all_logs, _ = await log_provider.get_logs(limit=10000)

    trade_logs = [
        l for l in all_logs
        if l.trade_id == trade_id or l.proposal_id == trade_id
    ]

    trade_logs = trade_logs[:limit]

    return LogListResponse(
        logs=[
            LogEntryResponse(
                id=l.id,
                timestamp=l.timestamp,
                level=l.level,
                category=l.category,
                message=l.message,
                source=l.source,
                details=l.details,
                trade_id=l.trade_id,
                proposal_id=l.proposal_id,
            )
            for l in trade_logs
        ],
        total=len(trade_logs),
        has_more=False,
        next_offset=None,
    )


@router.get("/categories")
async def list_categories():
    """List available log categories."""
    return {
        "categories": [cat.value for cat in LogCategory if cat != LogCategory.ALL],
        "levels": [level.value for level in LogLevel],
    }
