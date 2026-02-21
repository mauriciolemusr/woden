"""
Woden Trading Assistant - Market Tool Definitions

Claude tool_use schemas and executors for market data:
get_technicals, manage_watchlist.

Calls through existing market/ module singletons.
"""

import logging
from pathlib import Path
from typing import Any

from backend.config import config
from backend.market.indicators import get_indicator_calculator
from backend.market.quotes import get_quote_provider
from backend.market.watchlist import get_watchlist_manager

logger = logging.getLogger(__name__)

# Memory directory where the watchlist .md mirror lives
MEMORY_DIR = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory"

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
    """Calculate technical indicators for a ticker.

    Uses FMP pre-computed indicators when available (RSI-14, SMA-20, SMA-50,
    SMA-200, EMA-12, EMA-26). Falls back to a basic quote snapshot if FMP
    is not configured.
    """
    ticker = input["ticker"].upper().strip()
    provider = get_quote_provider()

    # Get quote for current price
    quote = await provider.get_quote(ticker)
    if quote is None:
        return {"error": f"No quote data available for {ticker}"}

    result: dict[str, Any] = {
        "symbol": ticker,
        "current_price": float(quote.last_price),
        "change": float(quote.change) if quote.change else None,
        "change_percent": float(quote.change_percent) if quote.change_percent else None,
        "volume": quote.volume,
        "pe_ratio": float(quote.pe_ratio) if quote.pe_ratio else None,
        "week_52_high": float(quote.week_52_high) if quote.week_52_high else None,
        "week_52_low": float(quote.week_52_low) if quote.week_52_low else None,
    }

    # Fetch real technical indicators from FMP if configured
    if config.get("fmp.api_key"):
        try:
            from backend.ai.tools.fmp import _fmp_get

            # Fetch RSI-14, SMA-20, SMA-50, SMA-200, EMA-12, EMA-26 in parallel
            import asyncio
            rsi_task = _fmp_get(
                "/technical-indicators/rsi",
                params={"symbol": ticker, "periodLength": 14, "timeframe": "1day"},
            )
            sma20_task = _fmp_get(
                "/technical-indicators/sma",
                params={"symbol": ticker, "periodLength": 20, "timeframe": "1day"},
            )
            sma50_task = _fmp_get(
                "/technical-indicators/sma",
                params={"symbol": ticker, "periodLength": 50, "timeframe": "1day"},
            )
            sma200_task = _fmp_get(
                "/technical-indicators/sma",
                params={"symbol": ticker, "periodLength": 200, "timeframe": "1day"},
            )
            ema12_task = _fmp_get(
                "/technical-indicators/ema",
                params={"symbol": ticker, "periodLength": 12, "timeframe": "1day"},
            )
            ema26_task = _fmp_get(
                "/technical-indicators/ema",
                params={"symbol": ticker, "periodLength": 26, "timeframe": "1day"},
            )

            rsi_data, sma20_data, sma50_data, sma200_data, ema12_data, ema26_data = (
                await asyncio.gather(
                    rsi_task, sma20_task, sma50_task, sma200_task,
                    ema12_task, ema26_task,
                    return_exceptions=True,
                )
            )

            technicals: dict[str, Any] = {}

            if isinstance(rsi_data, list) and rsi_data:
                technicals["rsi_14"] = rsi_data[0].get("rsi")
            if isinstance(sma20_data, list) and sma20_data:
                technicals["sma_20"] = sma20_data[0].get("sma")
            if isinstance(sma50_data, list) and sma50_data:
                technicals["sma_50"] = sma50_data[0].get("sma")
            if isinstance(sma200_data, list) and sma200_data:
                technicals["sma_200"] = sma200_data[0].get("sma")
            if isinstance(ema12_data, list) and ema12_data:
                technicals["ema_12"] = ema12_data[0].get("ema")
            if isinstance(ema26_data, list) and ema26_data:
                technicals["ema_26"] = ema26_data[0].get("ema")

            # Compute MACD from EMA-12 and EMA-26
            if technicals.get("ema_12") is not None and technicals.get("ema_26") is not None:
                technicals["macd"] = round(technicals["ema_12"] - technicals["ema_26"], 4)

            # Generate a signal summary
            price = float(quote.last_price)
            signals = []
            if technicals.get("rsi_14") is not None:
                rsi = technicals["rsi_14"]
                if rsi > 70:
                    signals.append("RSI overbought")
                elif rsi < 30:
                    signals.append("RSI oversold")
            if technicals.get("sma_50") and technicals.get("sma_200"):
                if technicals["sma_50"] > technicals["sma_200"]:
                    signals.append("Golden cross (SMA50 > SMA200)")
                else:
                    signals.append("Death cross (SMA50 < SMA200)")
            if technicals.get("sma_20") and price > technicals["sma_20"]:
                signals.append("Price above SMA20")
            elif technicals.get("sma_20"):
                signals.append("Price below SMA20")

            result["technicals"] = technicals
            result["signals"] = signals

        except Exception as e:
            logger.warning(f"FMP technicals fetch failed for {ticker}: {e}")
            result["technicals_error"] = str(e)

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
