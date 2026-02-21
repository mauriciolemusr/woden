"""
Woden Trading Assistant - Log Router API

REST API endpoints for log retrieval and filtering.
Reads activity from conversation_messages (tool calls, heartbeats, etc.).
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from enum import Enum
import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select, desc, func

from backend.db.connection import get_db
from backend.db.models.conversation import ConversationMessageModel


logger = logging.getLogger(__name__)

router = APIRouter(tags=["logs"])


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


_TOOL_CATEGORY_MAP = {
    "read_memory": "ai",
    "write_memory": "ai",
    "search_memory": "ai",
    "append_memory": "ai",
    "get_positions": "broker",
    "get_quote": "broker",
    "place_order": "broker",
    "get_account_balance": "broker",
    "get_order_history": "broker",
    "get_transactions": "broker",
    "get_option_chain": "broker",
    "get_option_expiry_dates": "broker",
    "lookup_symbol": "broker",
    "cancel_order": "broker",
    "reauthenticate_etrade": "broker",
    "send_telegram_message": "messaging",
}


def _categorize_tools(tool_names: list[str]) -> str:
    """Pick the most specific category from a list of tool names."""
    cats = {_TOOL_CATEGORY_MAP.get(t, "system") for t in tool_names}
    for priority in ("broker", "messaging", "ai"):
        if priority in cats:
            return priority
    return "system"


def _level_from_message_type(message_type: str) -> str:
    if message_type == "heartbeat":
        return "info"
    if message_type == "error":
        return "error"
    return "info"


def _build_message(tool_names: list[str], content: str | None, message_type: str) -> str:
    """Build a human-readable summary for the log entry."""
    if tool_names:
        return f"Called: {', '.join(tool_names)}"
    if content and len(content) > 120:
        return content[:120] + "…"
    return content or message_type


class LogProvider:
    """
    Log provider that reads activity from conversation_messages.
    """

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
        """Query conversation_messages for assistant actions."""
        try:
            async with get_db() as session:
                # Base: assistant messages with tool_calls, or heartbeat messages
                query = (
                    select(ConversationMessageModel)
                    .where(
                        ConversationMessageModel.role == "assistant",
                    )
                    .where(
                        (ConversationMessageModel.tool_calls.isnot(None))
                        | (ConversationMessageModel.message_type == "heartbeat")
                    )
                )

                if start_time:
                    query = query.where(ConversationMessageModel.created_at >= start_time)
                if end_time:
                    query = query.where(ConversationMessageModel.created_at <= end_time)

                # Count before pagination
                count_q = select(func.count()).select_from(query.subquery())
                total = (await session.execute(count_q)).scalar() or 0

                query = query.order_by(desc(ConversationMessageModel.created_at))
                query = query.offset(offset).limit(limit)

                result = await session.execute(query)
                messages = result.scalars().all()
        except Exception as e:
            logger.warning(f"Failed to query conversation_messages: {e}")
            return [], 0

        entries: list[LogEntry] = []
        for msg in messages:
            tool_names: list[str] = []
            if msg.tool_calls and isinstance(msg.tool_calls, dict):
                tool_names = msg.tool_calls.get("tools", [])
            elif msg.tool_calls and isinstance(msg.tool_calls, list):
                tool_names = [tc.get("name", "") for tc in msg.tool_calls if isinstance(tc, dict)]

            entry_category = "system"
            if msg.message_type == "heartbeat":
                entry_category = "system"
            elif tool_names:
                entry_category = _categorize_tools(tool_names)

            entry_level = _level_from_message_type(msg.message_type)
            message_text = _build_message(tool_names, msg.content, msg.message_type)

            entry = LogEntry(
                id=str(msg.id)[:12],
                timestamp=msg.created_at,
                level=entry_level,
                category=entry_category,
                message=message_text,
                source="woden",
                details={"tool_calls": msg.tool_calls} if msg.tool_calls else None,
            )

            # Apply post-query filters
            if level and entry.level != level.value:
                continue
            if category and category != LogCategory.ALL and entry.category != category.value:
                continue
            if search:
                sl = search.lower()
                if sl not in entry.message.lower() and not (entry.source and sl in entry.source.lower()):
                    continue

            entries.append(entry)

        return entries, total

    async def get_summary(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Get summary of log counts."""
        logs, _ = await self.get_logs(start_time=start_time, end_time=end_time, limit=10000)

        summary: dict[str, Any] = {
            "total": len(logs),
            "debug": 0,
            "info": 0,
            "warning": 0,
            "error": 0,
            "critical": 0,
            "categories": {},
        }

        for log in logs:
            lvl = log.level.lower()
            if lvl in summary:
                summary[lvl] += 1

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
