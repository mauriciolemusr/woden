"""
Woden Trading Assistant - Database Connection

Provides async database engine, session factory, and connection management.
"""

import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def get_database_url() -> str:
    """
    Get database URL from environment variables.

    Supports both DATABASE_URL and individual components.
    Defaults to a local PostgreSQL database for development.
    """
    # Check for complete database URL first
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        # Convert postgres:// to postgresql+asyncpg:// for async support
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif database_url.startswith("postgresql://"):
            database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return database_url

    # Build URL from components
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_user = os.getenv("DB_USER", "woden")
    db_password = os.getenv("DB_PASSWORD", "woden")
    db_name = os.getenv("DB_NAME", "woden")

    return f"postgresql+asyncpg://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"


def get_pool_config() -> dict:
    """
    Get connection pool configuration from environment.

    Returns:
        Dictionary of pool configuration options.
    """
    return {
        "pool_size": int(os.getenv("DB_POOL_SIZE", "5")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "10")),
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", "30")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),  # 30 minutes
        "pool_pre_ping": os.getenv("DB_POOL_PRE_PING", "true").lower() == "true",
    }


def create_engine(
    database_url: str | None = None,
    echo: bool | None = None,
    **kwargs,
) -> AsyncEngine:
    """
    Create an async SQLAlchemy engine with connection pooling.

    Args:
        database_url: Optional database URL override.
        echo: Whether to log SQL statements. Defaults to DEBUG mode.
        **kwargs: Additional engine options.

    Returns:
        Configured AsyncEngine instance.
    """
    url = database_url or get_database_url()

    if echo is None:
        echo = os.getenv("DB_ECHO", "false").lower() == "true"

    pool_config = get_pool_config()

    engine_options = {
        "echo": echo,
        **pool_config,
        **kwargs,
    }

    return create_async_engine(url, **engine_options)


# Global engine instance (lazy initialization)
_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """
    Get or create the global async engine instance.

    Returns:
        The global AsyncEngine instance.
    """
    global _engine
    if _engine is None:
        _engine = create_engine()
    return _engine


def create_session_factory(engine: AsyncEngine | None = None) -> async_sessionmaker[AsyncSession]:
    """
    Create an async session factory.

    Args:
        engine: Optional engine override. Uses global engine if not provided.

    Returns:
        Configured async_sessionmaker instance.
    """
    if engine is None:
        engine = get_engine()

    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


# Global session factory (lazy initialization)
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """
    Get or create the global session factory.

    Returns:
        The global async_sessionmaker instance.
    """
    global _session_factory
    if _session_factory is None:
        _session_factory = create_session_factory()
    return _session_factory


@asynccontextmanager
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Async context manager for database sessions.

    Usage:
        async with get_db() as session:
            result = await session.execute(query)

    Yields:
        AsyncSession instance that auto-commits on success
        and rolls back on exception.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_db_dependency() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency for database sessions.

    Usage:
        @app.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db_dependency)):
            ...

    Yields:
        AsyncSession instance for the request.
    """
    async with get_db() as session:
        yield session


async def init_db() -> None:
    """
    Initialize the database connection and verify connectivity.

    Call this during application startup to ensure the database
    is accessible and the connection pool is warmed up.
    """
    engine = get_engine()
    async with engine.begin() as conn:
        # Simple connectivity check
        await conn.execute(text("SELECT 1"))


async def close_db() -> None:
    """
    Close the database connection pool.

    Call this during application shutdown to cleanly
    release all database connections.
    """
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


# Import text for init_db query
from sqlalchemy import text
