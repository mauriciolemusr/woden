"""
Woden Trading Assistant - Log Repository

Repository for persistent log entry database operations.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.log import LogEntryModel, LogLevel
from backend.db.repositories.base import BaseRepository


class LogRepository(BaseRepository[LogEntryModel]):
    """
    Repository for log entry operations.

    Provides methods for creating and querying log entries.
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the log repository."""
        super().__init__(session, LogEntryModel)

    async def create_entry(
        self,
        level: str | LogLevel,
        category: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> LogEntryModel:
        """
        Create a new log entry.

        Args:
            level: Log level (debug, info, warning, error, critical).
            category: Log category (e.g., 'trading', 'broker', 'system').
            message: The log message.
            metadata: Optional additional structured data.

        Returns:
            The created log entry.
        """
        # Convert string to LogLevel enum if needed
        if isinstance(level, str):
            level = LogLevel(level.lower())

        entry = LogEntryModel(
            level=level,
            category=category,
            message=message,
            metadata_=metadata,
        )
        self.session.add(entry)
        await self.session.flush()
        await self.session.refresh(entry)
        return entry

    async def get_recent(self, limit: int = 100) -> list[LogEntryModel]:
        """
        Get recent log entries ordered by timestamp.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            List of log entries ordered by timestamp descending.
        """
        result = await self.session.execute(
            select(LogEntryModel)
            .order_by(LogEntryModel.timestamp.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_category(self, category: str, limit: int = 100) -> list[LogEntryModel]:
        """
        Get log entries by category.

        Args:
            category: The category to filter by.
            limit: Maximum number of entries to return.

        Returns:
            List of log entries for the given category.
        """
        result = await self.session.execute(
            select(LogEntryModel)
            .where(LogEntryModel.category == category)
            .order_by(LogEntryModel.timestamp.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_level(self, level: str | LogLevel, limit: int = 100) -> list[LogEntryModel]:
        """
        Get log entries by severity level.

        Args:
            level: The log level to filter by.
            limit: Maximum number of entries to return.

        Returns:
            List of log entries with the given level.
        """
        if isinstance(level, str):
            level = LogLevel(level.lower())

        result = await self.session.execute(
            select(LogEntryModel)
            .where(LogEntryModel.level == level)
            .order_by(LogEntryModel.timestamp.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_errors(self, limit: int = 100) -> list[LogEntryModel]:
        """
        Get error and critical log entries.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            List of error and critical log entries.
        """
        result = await self.session.execute(
            select(LogEntryModel)
            .where(LogEntryModel.level.in_([LogLevel.ERROR, LogLevel.CRITICAL]))
            .order_by(LogEntryModel.timestamp.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_in_range(
        self,
        start: datetime,
        end: datetime,
        category: str | None = None,
        level: str | LogLevel | None = None,
        limit: int = 1000,
    ) -> list[LogEntryModel]:
        """
        Get log entries within a date range.

        Args:
            start: Start datetime (inclusive).
            end: End datetime (inclusive).
            category: Optional category filter.
            level: Optional level filter.
            limit: Maximum number of entries to return.

        Returns:
            List of log entries in the date range.
        """
        query = (
            select(LogEntryModel)
            .where(LogEntryModel.timestamp >= start)
            .where(LogEntryModel.timestamp <= end)
        )

        if category:
            query = query.where(LogEntryModel.category == category)

        if level:
            if isinstance(level, str):
                level = LogLevel(level.lower())
            query = query.where(LogEntryModel.level == level)

        query = query.order_by(LogEntryModel.timestamp.desc()).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def delete_before(self, before: datetime) -> int:
        """
        Delete log entries older than a given timestamp.

        Useful for log rotation and cleanup.

        Args:
            before: Delete entries with timestamp before this time.

        Returns:
            Number of entries deleted.
        """
        result = await self.session.execute(
            delete(LogEntryModel).where(LogEntryModel.timestamp < before)
        )
        return result.rowcount

    async def search(
        self,
        query: str,
        category: str | None = None,
        level: str | LogLevel | None = None,
        limit: int = 100,
    ) -> list[LogEntryModel]:
        """
        Search log entries by message content.

        Args:
            query: Text to search for in messages.
            category: Optional category filter.
            level: Optional level filter.
            limit: Maximum number of entries to return.

        Returns:
            List of matching log entries.
        """
        stmt = select(LogEntryModel).where(
            LogEntryModel.message.ilike(f"%{query}%")
        )

        if category:
            stmt = stmt.where(LogEntryModel.category == category)

        if level:
            if isinstance(level, str):
                level = LogLevel(level.lower())
            stmt = stmt.where(LogEntryModel.level == level)

        stmt = stmt.order_by(LogEntryModel.timestamp.desc()).limit(limit)

        result = await self.session.execute(stmt)
        return list(result.scalars().all())
