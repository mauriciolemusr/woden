"""
Woden Trading Assistant - Market Data Module

Provides market data services including:
- Real-time quote fetching with caching
- Watchlist management
- Technical indicator calculations
- NYSE market calendar
- Opportunity scanner
"""

from .calendar import (
    MarketCalendar,
    get_market_calendar,
    set_market_calendar,
)
from .indicators import (
    TechnicalIndicatorCalculator,
    get_indicator_calculator,
)
from .quotes import (
    QuoteProvider,
    get_quote_provider,
    set_quote_provider,
)
from .scanner import (
    OpportunityScanner,
    get_opportunity_scanner,
    set_opportunity_scanner,
)
from .watchlist import (
    WatchlistManager,
    get_watchlist_manager,
    set_watchlist_manager,
)

__all__ = [
    # Calendar
    "MarketCalendar",
    "get_market_calendar",
    "set_market_calendar",
    # Indicators
    "TechnicalIndicatorCalculator",
    "get_indicator_calculator",
    # Quotes
    "QuoteProvider",
    "get_quote_provider",
    "set_quote_provider",
    # Scanner
    "OpportunityScanner",
    "get_opportunity_scanner",
    "set_opportunity_scanner",
    # Watchlist
    "WatchlistManager",
    "get_watchlist_manager",
    "set_watchlist_manager",
]
