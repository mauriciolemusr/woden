"""
Woden Trading Assistant - Database Module

Provides database connection management, base models, and common mixins.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.base import Base, TimestampMixin, UUIDMixin
from backend.db.connection import (
    close_db,
    create_engine,
    create_session_factory,
    get_db,
    get_db_dependency,
    get_engine,
    get_session_factory,
    init_db,
)

__all__ = [
    # Base and mixins
    "Base",
    "TimestampMixin",
    "UUIDMixin",
    # Session type
    "AsyncSession",
    # Connection management
    "get_db",
    "get_db_dependency",
    "get_engine",
    "get_session_factory",
    "create_engine",
    "create_session_factory",
    "init_db",
    "close_db",
]
