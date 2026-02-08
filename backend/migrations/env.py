"""
Woden Trading Assistant - Alembic Environment Configuration

This module configures Alembic for async database migrations using asyncpg.
It imports all models for autogenerate support and handles both
online and offline migration modes.
"""

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# Import Base and all models for autogenerate support
from backend.db.base import Base

# Import all models to ensure they're registered with Base.metadata
from backend.db.models import (
    TradeProposalModel,
    TradeEntryModel,
    OrderModel,
    OrderFillModel,
    PositionModel,
    StopMonitorModel,
    WatchlistModel,
    WatchlistItemModel,
    QuoteModel,
    PatternModel,
    MistakeModel,
    PersonaModel,
    TradingRuleModel,
    EvolutionEventModel,
    LogEntryModel,
    SystemSettingModel,
    WhatsAppSessionModel,
    NotificationPreferencesModel,
    TradingMemoryModel,
    DailyTradingLogModel,
    TradingSessionModel,
    ConversationMessageModel,
)

# Alembic Config object - provides access to values in alembic.ini
config = context.config

# Set up Python logging from the config file
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set target metadata for autogenerate support
target_metadata = Base.metadata


def get_database_url() -> str:
    """
    Get database URL from environment variables.

    Supports both DATABASE_URL and individual component variables.
    Converts postgres:// URLs to postgresql+asyncpg:// for async support.
    """
    # Check for complete database URL first
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        # Convert to async driver URL
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif database_url.startswith("postgresql://"):
            database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return database_url

    # Build URL from individual components
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_user = os.getenv("DB_USER", "woden")
    db_password = os.getenv("DB_PASSWORD", "woden")
    db_name = os.getenv("DB_NAME", "woden")

    return f"postgresql+asyncpg://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.

    This configures the context with just a URL and not an Engine,
    though an Engine is acceptable here as well. By skipping the Engine
    creation we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.
    """
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """
    Run migrations using the provided synchronous connection.

    This is called from within the async context after the connection
    has been established.
    """
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    Run migrations in 'online' mode using async engine.

    Creates an async engine and connection, then runs migrations
    within a synchronous callback.
    """
    # Override the URL in the config with our environment-based URL
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()

    # Create async engine with NullPool for migrations
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.

    Creates an async engine and runs migrations within an async context.
    """
    asyncio.run(run_async_migrations())


# Determine which mode to run in
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
