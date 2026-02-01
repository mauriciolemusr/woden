"""
Woden Trading Assistant - FastAPI Dependency Injection Helpers

Provides FastAPI Depends() functions for database sessions and repositories.
"""

from typing import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.connection import get_db_dependency
from backend.db.repositories import (
    TradeRepository,
    PositionRepository,
    MarketRepository,
    LogRepository,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency for database sessions.

    Usage:
        @app.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db)):
            ...

    Yields:
        AsyncSession instance for the request.
    """
    async for session in get_db_dependency():
        yield session


async def get_trade_repo(
    db: AsyncSession = Depends(get_db),
) -> TradeRepository:
    """
    FastAPI dependency for TradeRepository.

    Usage:
        @app.post("/proposals")
        async def create_proposal(
            trade_repo: TradeRepository = Depends(get_trade_repo)
        ):
            ...

    Args:
        db: Database session (injected)

    Returns:
        TradeRepository instance with active session
    """
    return TradeRepository(db)


async def get_position_repo(
    db: AsyncSession = Depends(get_db),
) -> PositionRepository:
    """
    FastAPI dependency for PositionRepository.

    Usage:
        @app.get("/positions")
        async def get_positions(
            position_repo: PositionRepository = Depends(get_position_repo)
        ):
            ...

    Args:
        db: Database session (injected)

    Returns:
        PositionRepository instance with active session
    """
    return PositionRepository(db)


async def get_market_repo(
    db: AsyncSession = Depends(get_db),
) -> MarketRepository:
    """
    FastAPI dependency for MarketRepository.

    Usage:
        @app.get("/quotes/{symbol}")
        async def get_quote(
            symbol: str,
            market_repo: MarketRepository = Depends(get_market_repo)
        ):
            ...

    Args:
        db: Database session (injected)

    Returns:
        MarketRepository instance with active session
    """
    return MarketRepository(db)


async def get_log_repo(
    db: AsyncSession = Depends(get_db),
) -> LogRepository:
    """
    FastAPI dependency for LogRepository.

    Usage:
        @app.get("/logs")
        async def get_logs(
            log_repo: LogRepository = Depends(get_log_repo)
        ):
            ...

    Args:
        db: Database session (injected)

    Returns:
        LogRepository instance with active session
    """
    return LogRepository(db)
