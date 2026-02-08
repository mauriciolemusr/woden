"""
Woden Trading Assistant - Market Tool Definitions

Claude tool_use schemas and executors for market data:
get_technicals, manage_watchlist.

Calls through existing market/ module singletons.
"""

import logging
from pathlib import Path
from typing import Any

from backend.market.indicators import get_indicator_calculator
from backend.market.quotes import get_quote_provider
from backend.market.watchlist import get_watchlist_manager

logger = logging.getLogger(__name__)

# Memory directory where the watchlist .md mirror lives
MEMORY_DIR = Path("data/woden_memory")

# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

GET_TECHNICALS_SCHEMA: dict[str, Any] = {
    "name": "get_technicals",
    "description": (
        "Get technical indicators for a stock: RSI (14), MACD (12/26/9), "
        "SMA 20/50/200, and overall signal strength. "
        "Requires recent price history from the quote provider."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g. AAPL)",
            },
        },
        "required": ["ticker"],
    },
}

MANAGE_WATCHLIST_SCHEMA: dict[str, Any] = {
    "name": "manage_watchlist",
    "description": (
        "Add, remove, or list symbols on the default watchlist. "
        "Also syncs a watchlist.md file in the memory directory."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "remove", "list"],
                "description": "Action to perform on the watchlist",
            },
            "ticker": {
                "type": "string",
                "description": "Ticker to add/remove (ignored for list)",
            },
        },
        "required": ["action"],
    },
}

MARKET_TOOL_SCHEMAS = [
    GET_TECHNICALS_SCHEMA,
    MANAGE_WATCHLIST_SCHEMA,
]

# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


async def execute_get_technicals(input: dict) -> dict:
    """Calculate technical indicators for a ticker."""
    ticker = input["ticker"].upper().strip()
    provider = get_quote_provider()
    calculator = get_indicator_calculator()

    # Get quote for current price
    quote = await provider.get_quote(ticker)
    if quote is None:
        return {"error": f"No quote data available for {ticker}"}

    # We need price history for indicator calculations.
    # The QuoteProvider caches single quotes; for technicals we need
    # historical closes.  If a broker client is attached, use its raw
    # API.  Otherwise, return what we can from the single quote.
    # For now, attempt to build a minimal result from what's available.

    result: dict[str, Any] = {
        "symbol": ticker,
        "current_price": float(quote.last_price),
    }

    # Try to compute indicators if we can get historical data via the
    # broker client.  The QuoteProvider holds a broker_client reference.
    try:
        broker = provider.broker_client
        if broker and hasattr(broker, "get_quotes"):
            # E*Trade doesn't provide historical OHLC via the quote
            # endpoint, so we report what we have and note the gap.
            pass
    except Exception:
        pass

    # If there's no historical data path, return the available snapshot
    result.update({
        "change": float(quote.change) if quote.change else None,
        "change_percent": float(quote.change_percent) if quote.change_percent else None,
        "volume": quote.volume,
        "pe_ratio": float(quote.pe_ratio) if quote.pe_ratio else None,
        "week_52_high": float(quote.week_52_high) if quote.week_52_high else None,
        "week_52_low": float(quote.week_52_low) if quote.week_52_low else None,
        "note": (
            "Full RSI/MACD/SMA require historical price bars. "
            "Connect a historical data source to enable these."
        ),
    })

    return result


async def execute_manage_watchlist(input: dict) -> dict:
    """Add, remove, or list watchlist symbols."""
    action = input["action"].lower()
    ticker = input.get("ticker", "").upper().strip()
    manager = get_watchlist_manager()

    if action == "add":
        if not ticker:
            return {"error": "ticker is required for add"}
        watchlist = manager.add_symbol(ticker)
        if watchlist is None:
            return {"error": "Failed to add symbol — no default watchlist"}
        _sync_watchlist_md(manager)
        return {
            "action": "added",
            "ticker": ticker,
            "watchlist": watchlist.symbols,
        }

    elif action == "remove":
        if not ticker:
            return {"error": "ticker is required for remove"}
        watchlist = manager.remove_symbol(ticker)
        if watchlist is None:
            return {"error": f"{ticker} not found in watchlist"}
        _sync_watchlist_md(manager)
        return {
            "action": "removed",
            "ticker": ticker,
            "watchlist": watchlist.symbols,
        }

    elif action == "list":
        symbols = manager.get_all_symbols()
        return {
            "action": "list",
            "watchlist": symbols,
            "count": len(symbols),
        }

    return {"error": f"Unknown action: {action}"}


def _sync_watchlist_md(manager) -> None:
    """Write a human-readable watchlist.md to the memory directory."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    symbols = manager.get_all_symbols()
    lines = ["# Watchlist", ""]
    for s in symbols:
        lines.append(f"- {s}")
    lines.append("")
    (MEMORY_DIR / "watchlist.md").write_text("\n".join(lines))


MARKET_TOOL_EXECUTORS: dict[str, Any] = {
    "get_technicals": execute_get_technicals,
    "manage_watchlist": execute_manage_watchlist,
}
