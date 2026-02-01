"""
Woden Trading Assistant - Memory Router API

REST API endpoints for Woden's memory system.
Provides endpoints for reading/writing long-term memories
and managing daily trading logs.
"""
from datetime import date, datetime
from typing import Any, Optional
from enum import Enum
from uuid import UUID
import logging

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_db
from backend.db.repositories.memory_repo import MemoryRepository, DailyLogRepository


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/memory", tags=["memory"])


# ============================================================================
# Enums and Models
# ============================================================================

class MemoryCategory(str, Enum):
    """Categories for organizing memories."""
    DECISION = "decision"
    PATTERN = "pattern"
    PREFERENCE = "preference"
    INSIGHT = "insight"
    LESSON = "lesson"


class DailyLogEntryType(str, Enum):
    """Types of daily log entries."""
    TRADE = "trade"
    NOTE = "note"
    ALERT = "alert"
    OBSERVATION = "observation"


# Request/Response Models
class WriteMemoryRequest(BaseModel):
    """Request to write a new memory."""
    category: MemoryCategory = Field(..., description="Memory category")
    content: str = Field(..., min_length=1, max_length=10000, description="Memory content")
    summary: Optional[str] = Field(None, max_length=500, description="Brief summary")
    symbol: Optional[str] = Field(None, max_length=20, description="Associated symbol")
    metadata: Optional[dict[str, Any]] = Field(None, description="Additional context")
    importance: float = Field(0.5, ge=0.0, le=1.0, description="Importance score")
    trade_id: Optional[str] = Field(None, description="Related trade ID")


class MemoryResponse(BaseModel):
    """Response containing a memory entry."""
    id: str
    category: str
    content: str
    summary: Optional[str] = None
    symbol: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None
    importance: float
    created_at: datetime
    last_accessed_at: Optional[datetime] = None
    trade_id: Optional[str] = None


class MemoryListResponse(BaseModel):
    """Response containing list of memories."""
    memories: list[MemoryResponse]
    total: int


class SearchMemoryRequest(BaseModel):
    """Request for memory search."""
    query: Optional[str] = Field(None, description="Text search query")
    category: Optional[MemoryCategory] = Field(None, description="Filter by category")
    symbol: Optional[str] = Field(None, description="Filter by symbol")
    min_importance: float = Field(0.0, ge=0.0, le=1.0, description="Minimum importance")
    limit: int = Field(20, ge=1, le=100, description="Maximum results")


class AddDailyLogEntryRequest(BaseModel):
    """Request to add an entry to daily log."""
    entry_type: DailyLogEntryType = Field(..., description="Type of entry")
    content: str = Field(..., min_length=1, max_length=5000, description="Entry content")
    metadata: Optional[dict[str, Any]] = Field(None, description="Additional context")


class DailyLogEntryResponse(BaseModel):
    """Response for a daily log entry."""
    timestamp: str
    type: str
    content: str
    metadata: Optional[dict[str, Any]] = None


class DailyLogResponse(BaseModel):
    """Response containing a daily log."""
    id: str
    log_date: date
    entries: list[DailyLogEntryResponse]
    summary: Optional[str] = None
    key_insights: Optional[list[str]] = None
    stats: Optional[dict[str, Any]] = None
    market_conditions: Optional[dict[str, Any]] = None
    trading_mode: str
    is_finalized: bool
    finalized_at: Optional[datetime] = None
    created_at: datetime


class FinalizeDailyLogRequest(BaseModel):
    """Request to finalize a daily log."""
    summary: Optional[str] = Field(None, description="Day summary")
    key_insights: Optional[list[str]] = Field(None, description="Key insights")
    stats: Optional[dict[str, Any]] = Field(None, description="Trading stats")
    market_conditions: Optional[dict[str, Any]] = Field(None, description="Market conditions")


# ============================================================================
# Dependency Injection
# ============================================================================

async def get_memory_repo(
    db: AsyncSession = Depends(get_db),
) -> MemoryRepository:
    """Get MemoryRepository instance."""
    return MemoryRepository(db)


async def get_daily_log_repo(
    db: AsyncSession = Depends(get_db),
) -> DailyLogRepository:
    """Get DailyLogRepository instance."""
    return DailyLogRepository(db)


# ============================================================================
# Memory Endpoints
# ============================================================================

@router.post("/write", response_model=MemoryResponse, status_code=201)
async def write_memory(
    request: WriteMemoryRequest,
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """
    Write a new memory to long-term storage.

    Memories persist across sessions and are used to provide
    context in Claude prompts for trading decisions.
    """
    try:
        trade_uuid = UUID(request.trade_id) if request.trade_id else None
    except ValueError:
        trade_uuid = None

    memory = await memory_repo.write(
        category=request.category.value,
        content=request.content,
        summary=request.summary,
        symbol=request.symbol,
        metadata=request.metadata,
        importance=request.importance,
        trade_id=trade_uuid,
    )

    logger.info(f"Wrote memory: {memory.id} ({request.category.value})")

    return MemoryResponse(
        id=str(memory.id),
        category=memory.category,
        content=memory.content,
        summary=memory.summary,
        symbol=memory.symbol,
        metadata=memory.metadata,
        importance=memory.importance,
        created_at=memory.created_at,
        last_accessed_at=memory.last_accessed_at,
        trade_id=str(memory.trade_id) if memory.trade_id else None,
    )


@router.get("/search", response_model=MemoryListResponse)
async def search_memories(
    query: Optional[str] = Query(None, description="Text search query"),
    category: Optional[MemoryCategory] = Query(None, description="Filter by category"),
    symbol: Optional[str] = Query(None, description="Filter by symbol"),
    min_importance: float = Query(0.0, ge=0.0, le=1.0, description="Minimum importance"),
    limit: int = Query(20, ge=1, le=100, description="Maximum results"),
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """
    Search memories with hybrid text + semantic search.

    Supports filtering by category, symbol, and importance.
    Results are ranked by relevance and importance.
    """
    memories = await memory_repo.search(
        query=query,
        category=category.value if category else None,
        symbol=symbol,
        min_importance=min_importance,
        limit=limit,
    )

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.post("/search", response_model=MemoryListResponse)
async def search_memories_post(
    request: SearchMemoryRequest,
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """
    Search memories (POST variant for complex queries).

    Same as GET /search but accepts body for more complex queries.
    """
    memories = await memory_repo.search(
        query=request.query,
        category=request.category.value if request.category else None,
        symbol=request.symbol,
        min_importance=request.min_importance,
        limit=request.limit,
    )

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.get("/recent", response_model=MemoryListResponse)
async def get_recent_memories(
    limit: int = Query(20, ge=1, le=100, description="Maximum results"),
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """Get most recent memories."""
    memories = await memory_repo.get_recent(limit=limit)

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.get("/important", response_model=MemoryListResponse)
async def get_important_memories(
    min_importance: float = Query(0.7, ge=0.0, le=1.0, description="Minimum importance"),
    limit: int = Query(20, ge=1, le=100, description="Maximum results"),
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """Get high-importance memories."""
    memories = await memory_repo.get_important(
        min_importance=min_importance,
        limit=limit,
    )

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.get("/category/{category}", response_model=MemoryListResponse)
async def get_memories_by_category(
    category: MemoryCategory,
    limit: int = Query(50, ge=1, le=100, description="Maximum results"),
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """Get memories by category."""
    memories = await memory_repo.get_by_category(
        category=category.value,
        limit=limit,
    )

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.get("/symbol/{symbol}", response_model=MemoryListResponse)
async def get_memories_by_symbol(
    symbol: str,
    limit: int = Query(20, ge=1, le=100, description="Maximum results"),
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """Get memories related to a specific symbol."""
    memories = await memory_repo.get_by_symbol(
        symbol=symbol,
        limit=limit,
    )

    return MemoryListResponse(
        memories=[
            MemoryResponse(
                id=str(m.id),
                category=m.category,
                content=m.content,
                summary=m.summary,
                symbol=m.symbol,
                metadata=m.metadata,
                importance=m.importance,
                created_at=m.created_at,
                last_accessed_at=m.last_accessed_at,
                trade_id=str(m.trade_id) if m.trade_id else None,
            )
            for m in memories
        ],
        total=len(memories),
    )


@router.delete("/{memory_id}")
async def delete_memory(
    memory_id: str,
    memory_repo: MemoryRepository = Depends(get_memory_repo),
):
    """Delete a memory by ID."""
    try:
        memory_uuid = UUID(memory_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid memory ID format")

    deleted = await memory_repo.delete(memory_uuid)

    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found")

    logger.info(f"Deleted memory: {memory_id}")

    return {"message": "Memory deleted", "id": memory_id}


# ============================================================================
# Daily Log Endpoints
# ============================================================================

@router.get("/daily", response_model=DailyLogResponse)
async def get_daily_log(
    log_date: Optional[date] = Query(None, description="Date (defaults to today)"),
    daily_log_repo: DailyLogRepository = Depends(get_daily_log_repo),
):
    """
    Get the daily trading log for a specific date.

    Creates a new log if one doesn't exist for the date.
    """
    daily_log = await daily_log_repo.get_or_create_daily(log_date=log_date)

    return DailyLogResponse(
        id=str(daily_log.id),
        log_date=daily_log.log_date,
        entries=[
            DailyLogEntryResponse(
                timestamp=e.get("timestamp", ""),
                type=e.get("type", "note"),
                content=e.get("content", ""),
                metadata=e.get("metadata"),
            )
            for e in (daily_log.entries or [])
        ],
        summary=daily_log.summary,
        key_insights=daily_log.key_insights,
        stats=daily_log.stats,
        market_conditions=daily_log.market_conditions,
        trading_mode=daily_log.trading_mode,
        is_finalized=daily_log.is_finalized,
        finalized_at=daily_log.finalized_at,
        created_at=daily_log.created_at,
    )


@router.post("/daily/entry", response_model=DailyLogResponse)
async def add_daily_log_entry(
    request: AddDailyLogEntryRequest,
    log_date: Optional[date] = Query(None, description="Date (defaults to today)"),
    daily_log_repo: DailyLogRepository = Depends(get_daily_log_repo),
):
    """
    Add an entry to the daily trading log.

    Entries accumulate during the day and can be summarized
    when the session ends.
    """
    try:
        daily_log = await daily_log_repo.add_entry(
            entry_type=request.entry_type.value,
            content=request.content,
            metadata=request.metadata,
            log_date=log_date,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    logger.info(f"Added daily log entry: {request.entry_type.value}")

    return DailyLogResponse(
        id=str(daily_log.id),
        log_date=daily_log.log_date,
        entries=[
            DailyLogEntryResponse(
                timestamp=e.get("timestamp", ""),
                type=e.get("type", "note"),
                content=e.get("content", ""),
                metadata=e.get("metadata"),
            )
            for e in (daily_log.entries or [])
        ],
        summary=daily_log.summary,
        key_insights=daily_log.key_insights,
        stats=daily_log.stats,
        market_conditions=daily_log.market_conditions,
        trading_mode=daily_log.trading_mode,
        is_finalized=daily_log.is_finalized,
        finalized_at=daily_log.finalized_at,
        created_at=daily_log.created_at,
    )


@router.post("/daily/finalize", response_model=DailyLogResponse)
async def finalize_daily_log(
    request: FinalizeDailyLogRequest,
    log_date: Optional[date] = Query(None, description="Date (defaults to today)"),
    daily_log_repo: DailyLogRepository = Depends(get_daily_log_repo),
):
    """
    Finalize a daily log with summary and insights.

    This marks the log as complete and should be called
    at the end of a trading session.
    """
    daily_log = await daily_log_repo.finalize(
        log_date=log_date,
        summary=request.summary,
        key_insights=request.key_insights,
        stats=request.stats,
        market_conditions=request.market_conditions,
    )

    if not daily_log:
        raise HTTPException(status_code=404, detail="Daily log not found")

    logger.info(f"Finalized daily log for {daily_log.log_date}")

    return DailyLogResponse(
        id=str(daily_log.id),
        log_date=daily_log.log_date,
        entries=[
            DailyLogEntryResponse(
                timestamp=e.get("timestamp", ""),
                type=e.get("type", "note"),
                content=e.get("content", ""),
                metadata=e.get("metadata"),
            )
            for e in (daily_log.entries or [])
        ],
        summary=daily_log.summary,
        key_insights=daily_log.key_insights,
        stats=daily_log.stats,
        market_conditions=daily_log.market_conditions,
        trading_mode=daily_log.trading_mode,
        is_finalized=daily_log.is_finalized,
        finalized_at=daily_log.finalized_at,
        created_at=daily_log.created_at,
    )


@router.get("/daily/recent", response_model=list[DailyLogResponse])
async def get_recent_daily_logs(
    limit: int = Query(7, ge=1, le=30, description="Number of days"),
    include_unfinalized: bool = Query(False, description="Include unfinalized logs"),
    daily_log_repo: DailyLogRepository = Depends(get_daily_log_repo),
):
    """Get recent daily logs."""
    logs = await daily_log_repo.get_recent_logs(
        limit=limit,
        include_unfinalized=include_unfinalized,
    )

    return [
        DailyLogResponse(
            id=str(log.id),
            log_date=log.log_date,
            entries=[
                DailyLogEntryResponse(
                    timestamp=e.get("timestamp", ""),
                    type=e.get("type", "note"),
                    content=e.get("content", ""),
                    metadata=e.get("metadata"),
                )
                for e in (log.entries or [])
            ],
            summary=log.summary,
            key_insights=log.key_insights,
            stats=log.stats,
            market_conditions=log.market_conditions,
            trading_mode=log.trading_mode,
            is_finalized=log.is_finalized,
            finalized_at=log.finalized_at,
            created_at=log.created_at,
        )
        for log in logs
    ]


@router.get("/categories")
async def list_memory_categories():
    """List available memory categories and entry types."""
    return {
        "memory_categories": [cat.value for cat in MemoryCategory],
        "daily_log_entry_types": [entry_type.value for entry_type in DailyLogEntryType],
    }
