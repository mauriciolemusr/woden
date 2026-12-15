"""
Woden Raven Network — Universe Manager

Manages the 1000+ ticker universe for Raven scanning.
Each sector Raven gets a slice of its sector; cross-sector Ravens get the full list.

Refresh: daily at 07:00 CT via scheduler job.
Storage: data/ravens/universe.json
"""

import json
import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

UNIVERSE_PATH = Path(__file__).parent.parent.parent / "data" / "ravens" / "universe.json"

# Base screener parameters for all sectors
BASE_PARAMS = {
    "marketCapMoreThan": 300_000_000,
    "priceMoreThan": 5.0,
    "volumeMoreThan": 100_000,
    "country": "US",
    "exchange": "NYSE,NASDAQ",
    "limit": 100,
}

# Raven → sector mapping. None = cross-sector (gets full universe)
RAVEN_SECTOR_MAP: dict[str, str | None] = {
    "huginn": "Technology",
    "muninn": "Healthcare",
    "skadi": "Energy",
    "fenrir": "Financial Services",
    "freya": "Consumer Cyclical",
    "thor": "Industrials",
    "aegir": "Consumer Defensive",
    "baldur": "Real Estate",
    "odr": "Communication Services",
    "frigg": "Utilities",
    # Cross-sector ravens
    "tyr": None,
    "loki": None,
    "hel": None,
    "ran": None,
    "geri": None,
    "heimdall": None,
}

SECTORS = [
    "Technology", "Healthcare", "Energy", "Financial Services",
    "Consumer Cyclical", "Industrials", "Consumer Defensive",
    "Real Estate", "Communication Services", "Utilities", "Basic Materials",
]


# ---------------------------------------------------------------------------
# Universe refresh
# ---------------------------------------------------------------------------

async def refresh_universe() -> dict[str, Any]:
    """
    Refresh the full ticker universe via FMP stock screener.

    Makes one screener call per sector → writes universe.json.

    Returns:
        Summary dict with sector counts and total.
    """
    from backend.ai.tools.fmp import execute_get_stock_screener

    universe: dict[str, list[str]] = {}
    total = 0

    for sector in SECTORS:
        try:
            params = {**BASE_PARAMS, "sector": sector}
            result = await execute_get_stock_screener(params)

            if isinstance(result, dict) and "error" in result:
                logger.warning(f"Universe refresh: {sector} screener error: {result['error']}")
                universe[sector] = []
                continue

            tickers = []
            items = result if isinstance(result, list) else result.get("results", [])
            for item in items:
                sym = item.get("symbol", "")
                if sym and "." not in sym and len(sym) <= 5:
                    tickers.append(sym)

            universe[sector] = tickers
            total += len(tickers)
            logger.debug(f"Universe: {sector} → {len(tickers)} tickers")

        except Exception as e:
            logger.warning(f"Universe refresh: {sector} failed: {e}")
            universe[sector] = []

    # Build output
    data = {
        "sectors": universe,
        "total_tickers": total,
        "refreshed_at": time.time(),
    }

    # Write to disk
    UNIVERSE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        UNIVERSE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        logger.info(f"Universe refreshed: {total} tickers across {len(SECTORS)} sectors")
    except OSError as e:
        logger.error(f"Failed to write universe.json: {e}")

    return {"total_tickers": total, "sectors": {s: len(t) for s, t in universe.items()}}


# ---------------------------------------------------------------------------
# Universe access
# ---------------------------------------------------------------------------

def _load_universe() -> dict[str, Any]:
    """Load universe.json from disk."""
    if not UNIVERSE_PATH.exists():
        return {}
    try:
        return json.loads(UNIVERSE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def get_universe_for_raven(name: str, limit: int = 80) -> list[str]:
    """
    Get the ticker slice for a specific Raven.

    Sector ravens get their sector's tickers.
    Cross-sector ravens get an empty list (they use their own screeners).

    Args:
        name: Raven name.
        limit: Max tickers to return.

    Returns:
        List of ticker symbols.
    """
    sector = RAVEN_SECTOR_MAP.get(name)
    if sector is None:
        return []  # Cross-sector ravens define their own universe

    data = _load_universe()
    sectors = data.get("sectors", {})
    tickers = sectors.get(sector, [])
    return tickers[:limit]


def universe_is_fresh(max_age_hours: float = 25.0) -> bool:
    """Check if the universe was refreshed recently enough."""
    data = _load_universe()
    refreshed_at = data.get("refreshed_at")
    if not refreshed_at:
        return False
    age_hours = (time.time() - refreshed_at) / 3600
    return age_hours < max_age_hours
