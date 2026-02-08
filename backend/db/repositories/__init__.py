"""
Woden Trading Assistant - Database Repositories

Repository pattern implementations for database operations.
Provides typed, async CRUD operations for all domain entities.
"""

from .base import BaseRepository
from .conversation_repo import ConversationRepository
from .log_repo import LogRepository
from .market_repo import MarketRepository, WatchlistRepository
from .memory_repo import DailyLogRepository, MemoryRepository
from .position_repo import PositionRepository, StopMonitorRepository
from .settings_repo import SettingsRepository
from .trade_repo import TradeEntryRepository, TradeRepository

__all__ = [
    # Base
    "BaseRepository",
    # Trade
    "TradeRepository",
    "TradeEntryRepository",
    # Position
    "PositionRepository",
    "StopMonitorRepository",
    # Market
    "MarketRepository",
    "WatchlistRepository",
    # Log
    "LogRepository",
    # Settings
    "SettingsRepository",
    # Memory
    "MemoryRepository",
    "DailyLogRepository",
    # Conversation
    "ConversationRepository",
]
