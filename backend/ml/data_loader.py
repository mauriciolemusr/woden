"""
Woden v2 — Data Loader for Regime Detection

Loads OHLCV data from FMP and caches in parquet files.
Automatically includes SPY and VIX for cross-asset features.

Cache: data/cache/prices/{ticker}.parquet
Staleness: re-fetch if cache older than 1 trading day.
"""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from backend.config import config

logger = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path("data/cache/prices")


def _get_cache_dir() -> Path:
    cache_dir = Path(config.get("regime.cache_dir", str(DEFAULT_CACHE_DIR)))
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def _cache_path(ticker: str) -> Path:
    return _get_cache_dir() / f"{ticker.replace('^', '_')}.parquet"


def _is_cache_fresh(path: Path, max_age_hours: int = 18) -> bool:
    """Check if cached file is fresh enough (default: 18 hours for daily data)."""
    if not path.exists():
        return False
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    age = datetime.now(timezone.utc) - mtime
    return age < timedelta(hours=max_age_hours)


async def _fetch_ohlcv_from_fmp(ticker: str, lookback_days: int) -> pd.DataFrame | None:
    """Fetch OHLCV data from FMP API and return as DataFrame."""
    try:
        from backend.ai.tools.fmp import _fmp_get
    except ImportError:
        logger.error("Cannot import FMP client")
        return None

    now = datetime.now(timezone.utc)
    from_date = (now - timedelta(days=lookback_days + 30)).strftime("%Y-%m-%d")
    to_date = now.strftime("%Y-%m-%d")

    try:
        data = await _fmp_get(
            "/historical-price-eod/full",
            params={"symbol": ticker, "from": from_date, "to": to_date},
        )
    except Exception as e:
        logger.warning(f"FMP fetch failed for {ticker}: {e}")
        return None

    # FMP returns {"symbol": "...", "historical": [...]}
    historical = data.get("historical", []) if isinstance(data, dict) else data
    if not historical:
        logger.warning(f"No historical data returned for {ticker}")
        return None

    df = pd.DataFrame(historical)

    # Ensure required columns exist
    required = {"date", "open", "high", "low", "close", "volume"}
    if not required.issubset(df.columns):
        logger.warning(f"Missing columns for {ticker}: {required - set(df.columns)}")
        return None

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # Keep only required columns + adjClose if available
    keep = [c for c in ["date", "open", "high", "low", "close", "volume", "adjClose"] if c in df.columns]
    df = df[keep]

    return df


async def load_ticker_data(ticker: str, lookback_days: int = 504) -> pd.DataFrame | None:
    """
    Load OHLCV data for a single ticker, using cache when fresh.

    Args:
        ticker: Stock ticker or index symbol (e.g. AAPL, SPY, ^VIX)
        lookback_days: Number of calendar days to load

    Returns:
        DataFrame with OHLCV data or None on failure.
    """
    cache = _cache_path(ticker)

    if _is_cache_fresh(cache):
        try:
            df = pd.read_parquet(cache)
            # Check if cache covers enough history
            if len(df) >= lookback_days * 0.6:  # ~60% of calendar days are trading days
                logger.debug(f"Cache hit for {ticker} ({len(df)} rows)")
                return df
        except Exception:
            logger.debug(f"Cache read failed for {ticker}, re-fetching")

    # Fetch from FMP
    df = await _fetch_ohlcv_from_fmp(ticker, lookback_days)
    if df is None:
        # Try reading stale cache as fallback
        if cache.exists():
            try:
                logger.info(f"Using stale cache for {ticker}")
                return pd.read_parquet(cache)
            except Exception:
                pass
        return None

    # Write cache
    try:
        df.to_parquet(cache, index=False)
        logger.debug(f"Cached {len(df)} rows for {ticker}")
    except Exception as e:
        logger.warning(f"Failed to cache {ticker}: {e}")

    return df


async def load_training_data(
    tickers: list[str],
    lookback_days: int = 504,
) -> dict[str, pd.DataFrame]:
    """
    Load OHLCV data for multiple tickers plus SPY and VIX.

    Args:
        tickers: List of ticker symbols to load.
        lookback_days: Calendar days of history (default 504 ≈ 2 years).

    Returns:
        Dict of ticker -> OHLCV DataFrame.
        Always attempts to include 'SPY' and '^VIX' keys.
        Tickers that fail to load are skipped with a warning.
    """
    # Ensure SPY and VIX are included
    all_tickers = list(dict.fromkeys(tickers + ["SPY", "^VIX"]))

    results: dict[str, pd.DataFrame] = {}
    failed: list[str] = []

    for ticker in all_tickers:
        df = await load_ticker_data(ticker, lookback_days)
        if df is not None and len(df) > 50:
            results[ticker] = df
        else:
            failed.append(ticker)
            logger.warning(f"Skipping {ticker}: insufficient data")

    if failed:
        logger.warning(f"Failed to load {len(failed)} tickers: {failed}")

    return results
