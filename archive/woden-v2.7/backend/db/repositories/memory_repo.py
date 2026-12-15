"""
Woden Trading Assistant - Memory Repository

Repository for trading memory and daily log database operations.
Provides semantic search, category-based queries, and daily log management.
"""

from datetime import date, datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import select, func, desc, and_, or_, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.trading_memory import TradingMemoryModel
from backend.db.models.daily_log import DailyTradingLogModel
from backend.db.repositories.base import BaseRepository


class MemoryRepository(BaseRepository[TradingMemoryModel]):
    """
    Repository for trading memory operations.

    Provides methods for writing, searching, and retrieving
    long-term persistent memories with semantic search support.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the memory repository."""
        super().__init__(session, TradingMemoryModel)

    async def write(
        self,
        category: str,
        content: str,
        summary: Optional[str] = None,
        symbol: Optional[str] = None,
        metadata: Optional[dict] = None,
        importance: float = 0.5,
        embedding: Optional[list[float]] = None,
        trade_id: Optional[UUID] = None,
    ) -> TradingMemoryModel:
        """
        Write a new memory to the database.

        Args:
            category: Category type (decision, pattern, preference, insight, lesson)
            content: Full content of the memory
            summary: Brief summary for quick lookup
            symbol: Optional associated symbol
            metadata: Additional context as dict
            importance: Importance score 0.0-1.0
            embedding: Vector embedding for semantic search
            trade_id: Optional reference to related trade

        Returns:
            The created TradingMemoryModel instance.
        """
        memory_data = {
            "category": category,
            "content": content,
            "summary": summary,
            "symbol": symbol.upper() if symbol else None,
            "metadata": metadata,
            "importance": importance,
            "embedding": embedding,
            "trade_id": trade_id,
        }
        return await self.create(memory_data)

    async def search(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        symbol: Optional[str] = None,
        min_importance: float = 0.0,
        limit: int = 20,
        embedding: Optional[list[float]] = None,
    ) -> list[TradingMemoryModel]:
        """
        Search memories with hybrid BM25-style text + vector search.

        This implements a hybrid search approach:
        1. Text search using ILIKE on content and summary
        2. Category and symbol filtering
        3. Importance-based ordering when no query
        4. Vector similarity when embeddings are provided (future)

        Args:
            query: Text query for content/summary search
            category: Filter by category
            symbol: Filter by symbol
            min_importance: Minimum importance score
            limit: Maximum results to return
            embedding: Query embedding for semantic search (future)

        Returns:
            List of matching TradingMemoryModel instances.
        """
        conditions = []

        # Category filter
        if category:
            conditions.append(TradingMemoryModel.category == category)

        # Symbol filter
        if symbol:
            conditions.append(TradingMemoryModel.symbol == symbol.upper())

        # Importance filter
        conditions.append(TradingMemoryModel.importance >= min_importance)

        # Build base query
        stmt = select(TradingMemoryModel)

        if conditions:
            stmt = stmt.where(and_(*conditions))

        # Text search using ILIKE
        if query:
            query_pattern = f"%{query}%"
            stmt = stmt.where(
                or_(
                    TradingMemoryModel.content.ilike(query_pattern),
                    TradingMemoryModel.summary.ilike(query_pattern),
                )
            )
            # Order by recency for text searches
            stmt = stmt.order_by(desc(TradingMemoryModel.created_at))
        else:
            # Order by importance when no query
            stmt = stmt.order_by(
                desc(TradingMemoryModel.importance),
                desc(TradingMemoryModel.created_at),
            )

        stmt = stmt.limit(limit)

        result = await self.session.execute(stmt)
        memories = list(result.scalars().all())

        # Update last_accessed_at for retrieved memories
        for memory in memories:
            memory.last_accessed_at = datetime.utcnow()
        await self.session.flush()

        return memories

    async def get_by_category(
        self,
        category: str,
        limit: int = 50,
    ) -> list[TradingMemoryModel]:
        """
        Get memories by category ordered by importance and recency.

        Args:
            category: The category to filter by
            limit: Maximum results to return

        Returns:
            List of memories in the category.
        """
        result = await self.session.execute(
            select(TradingMemoryModel)
            .where(TradingMemoryModel.category == category)
            .order_by(
                desc(TradingMemoryModel.importance),
                desc(TradingMemoryModel.created_at),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_symbol(
        self,
        symbol: str,
        limit: int = 20,
    ) -> list[TradingMemoryModel]:
        """
        Get memories related to a specific symbol.

        Args:
            symbol: The ticker symbol
            limit: Maximum results to return

        Returns:
            List of memories for the symbol.
        """
        result = await self.session.execute(
            select(TradingMemoryModel)
            .where(TradingMemoryModel.symbol == symbol.upper())
            .order_by(
                desc(TradingMemoryModel.importance),
                desc(TradingMemoryModel.created_at),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_recent(
        self,
        limit: int = 20,
    ) -> list[TradingMemoryModel]:
        """
        Get most recent memories.

        Args:
            limit: Maximum results to return

        Returns:
            List of recent memories.
        """
        result = await self.session.execute(
            select(TradingMemoryModel)
            .order_by(desc(TradingMemoryModel.created_at))
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_important(
        self,
        min_importance: float = 0.7,
        limit: int = 20,
    ) -> list[TradingMemoryModel]:
        """
        Get high-importance memories.

        Args:
            min_importance: Minimum importance threshold
            limit: Maximum results to return

        Returns:
            List of important memories.
        """
        result = await self.session.execute(
            select(TradingMemoryModel)
            .where(TradingMemoryModel.importance >= min_importance)
            .order_by(
                desc(TradingMemoryModel.importance),
                desc(TradingMemoryModel.created_at),
            )
            .limit(limit)
        )
        return list(result.scalars().all())


class DailyLogRepository(BaseRepository[DailyTradingLogModel]):
    """
    Repository for daily trading log operations.

    Manages session-scoped daily notes with pre-compaction pattern.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the daily log repository."""
        super().__init__(session, DailyTradingLogModel)

    async def get_daily(
        self,
        log_date: Optional[date] = None,
    ) -> Optional[DailyTradingLogModel]:
        """
        Get the daily log for a specific date.

        Args:
            log_date: The date to get (defaults to today)

        Returns:
            The daily log if it exists, None otherwise.
        """
        target_date = log_date or date.today()
        result = await self.session.execute(
            select(DailyTradingLogModel)
            .where(DailyTradingLogModel.log_date == target_date)
        )
        return result.scalar_one_or_none()

    async def get_or_create_daily(
        self,
        log_date: Optional[date] = None,
        trading_mode: str = "supervised",
    ) -> DailyTradingLogModel:
        """
        Get or create the daily log for a specific date.

        Args:
            log_date: The date to get/create (defaults to today)
            trading_mode: Trading mode for new log

        Returns:
            The daily log (existing or newly created).
        """
        target_date = log_date or date.today()

        existing = await self.get_daily(target_date)
        if existing:
            return existing

        # Create new daily log
        log_data = {
            "log_date": target_date,
            "entries": [],
            "trading_mode": trading_mode,
            "is_finalized": False,
        }
        return await self.create(log_data)

    async def add_entry(
        self,
        entry_type: str,
        content: str,
        metadata: Optional[dict] = None,
        log_date: Optional[date] = None,
    ) -> DailyTradingLogModel:
        """
        Add an entry to the daily log.

        Args:
            entry_type: Type of entry (trade, note, alert, observation)
            content: Entry content
            metadata: Additional context
            log_date: Date for the log (defaults to today)

        Returns:
            The updated daily log.
        """
        daily_log = await self.get_or_create_daily(log_date)

        if daily_log.is_finalized:
            raise ValueError(f"Cannot add entries to finalized log for {log_date}")

        # Build entry
        entry = {
            "timestamp": datetime.utcnow().isoformat(),
            "type": entry_type,
            "content": content,
            "metadata": metadata or {},
        }

        # Append to entries (create new list to trigger update)
        entries = list(daily_log.entries or [])
        entries.append(entry)
        daily_log.entries = entries

        await self.session.flush()
        await self.session.refresh(daily_log)
        return daily_log

    async def finalize(
        self,
        log_date: Optional[date] = None,
        summary: Optional[str] = None,
        key_insights: Optional[list[str]] = None,
        stats: Optional[dict] = None,
        market_conditions: Optional[dict] = None,
    ) -> Optional[DailyTradingLogModel]:
        """
        Finalize a daily log (mark as compacted).

        Args:
            log_date: Date of log to finalize
            summary: AI-generated summary
            key_insights: Key insights from the day
            stats: Trading statistics
            market_conditions: Market conditions observed

        Returns:
            The finalized daily log, or None if not found.
        """
        daily_log = await self.get_daily(log_date)
        if not daily_log:
            return None

        if daily_log.is_finalized:
            return daily_log

        daily_log.summary = summary
        daily_log.key_insights = key_insights
        daily_log.stats = stats
        daily_log.market_conditions = market_conditions
        daily_log.is_finalized = True
        daily_log.finalized_at = datetime.utcnow()

        await self.session.flush()
        await self.session.refresh(daily_log)
        return daily_log

    async def get_recent_logs(
        self,
        limit: int = 7,
        include_unfinalized: bool = False,
    ) -> list[DailyTradingLogModel]:
        """
        Get recent daily logs.

        Args:
            limit: Maximum number of logs to return
            include_unfinalized: Include logs not yet finalized

        Returns:
            List of recent daily logs.
        """
        stmt = select(DailyTradingLogModel)

        if not include_unfinalized:
            stmt = stmt.where(DailyTradingLogModel.is_finalized == True)

        stmt = stmt.order_by(desc(DailyTradingLogModel.log_date)).limit(limit)

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_logs_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[DailyTradingLogModel]:
        """
        Get daily logs within a date range.

        Args:
            start_date: Start date (inclusive)
            end_date: End date (inclusive)

        Returns:
            List of daily logs in the range.
        """
        result = await self.session.execute(
            select(DailyTradingLogModel)
            .where(
                and_(
                    DailyTradingLogModel.log_date >= start_date,
                    DailyTradingLogModel.log_date <= end_date,
                )
            )
            .order_by(DailyTradingLogModel.log_date)
        )
        return list(result.scalars().all())
