"""
Woden Trading Assistant - Database Repositories

Repository pattern implementations for database operations.
Provides typed, async CRUD operations for all domain entities.
"""

from .base import BaseRepository
from .trade_repo import TradeRepository, TradeEntryRepository
from .position_repo import PositionRepository, StopMonitorRepository
from .market_repo import MarketRepository, WatchlistRepository
from .log_repo import LogRepository
from .settings_repo import SettingsRepository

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
]
