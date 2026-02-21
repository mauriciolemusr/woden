"""
Woden v2 — Feature Engineering Pipeline for Regime Detection

Computes per-stock and cross-asset features from raw OHLCV data.
All features are derived locally — no extra API calls needed.

Per-stock features (from OHLCV):
  - Log returns (1-day, 5-day)
  - Realized volatility (20-day rolling std of returns)
  - Volume ratio (volume / 20-day avg volume)
  - RSI-14 (computed locally from close prices)
  - SMA ratios (close/SMA-20, close/SMA-50)
  - ATR normalized (14-day ATR / close price)
  - High-low range ratio (daily range / 20-day avg range)
  - Consecutive direction count (up/down streak length)

Cross-asset features (from SPY + VIX):
  - SPY return (market direction)
  - SPY volatility (market vol regime)
  - VIX level (fear/greed)
  - VIX change (acceleration of fear)
"""

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Compute RSI from close prices."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi


def _compute_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Compute Average True Range."""
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


def _compute_streak(returns: pd.Series) -> pd.Series:
    """
    Compute consecutive direction streak.

    Positive values = consecutive up days, negative = consecutive down days.
    """
    sign = returns.apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    streak = pd.Series(0, index=returns.index, dtype=float)

    current_streak = 0
    prev_sign = 0
    for i in range(len(sign)):
        s = sign.iloc[i]
        if s == prev_sign and s != 0:
            current_streak += s  # accumulate in direction
        elif s != 0:
            current_streak = s  # reset
        else:
            current_streak = 0
        streak.iloc[i] = current_streak
        prev_sign = s

    return streak


def extract_features(
    ohlcv_df: pd.DataFrame,
    spy_df: pd.DataFrame | None = None,
    vix_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Extract ML features from OHLCV data.

    Args:
        ohlcv_df: DataFrame with columns: date, open, high, low, close, volume.
                  Must be sorted by date ascending.
        spy_df:   SPY OHLCV DataFrame (same format). Optional.
        vix_df:   VIX OHLCV DataFrame (same format). Optional.

    Returns:
        DataFrame of features, NaN-dropped after rolling window warmup.
        Index aligned with ohlcv_df dates.
    """
    df = ohlcv_df.copy()

    # Ensure sorted by date
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").reset_index(drop=True)

    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    volume = df["volume"].astype(float)

    features = pd.DataFrame(index=df.index)

    # Preserve date for later alignment
    if "date" in df.columns:
        features["date"] = df["date"]

    # --- Per-stock features ---

    # Log returns (1-day, 5-day)
    features["log_return_1d"] = np.log(close / close.shift(1))
    features["log_return_5d"] = np.log(close / close.shift(5))

    # Realized volatility (20-day rolling std of 1-day returns)
    features["realized_vol_20d"] = features["log_return_1d"].rolling(20).std()

    # Volume ratio (volume / 20-day avg volume)
    vol_ma20 = volume.rolling(20).mean()
    features["volume_ratio"] = volume / vol_ma20.replace(0, np.nan)

    # RSI-14
    features["rsi_14"] = _compute_rsi(close, 14)

    # SMA ratios (close/SMA-20, close/SMA-50)
    sma_20 = close.rolling(20).mean()
    sma_50 = close.rolling(50).mean()
    features["close_sma20_ratio"] = close / sma_20.replace(0, np.nan)
    features["close_sma50_ratio"] = close / sma_50.replace(0, np.nan)

    # ATR normalized (14-day ATR / close price)
    atr_14 = _compute_atr(high, low, close, 14)
    features["atr_normalized"] = atr_14 / close.replace(0, np.nan)

    # High-low range ratio (daily range / 20-day avg range)
    daily_range = high - low
    avg_range_20 = daily_range.rolling(20).mean()
    features["range_ratio"] = daily_range / avg_range_20.replace(0, np.nan)

    # Consecutive direction count
    features["streak"] = _compute_streak(features["log_return_1d"])

    # --- Cross-asset features ---
    if spy_df is not None and len(spy_df) > 0:
        spy = spy_df.copy()
        if "date" in spy.columns:
            spy["date"] = pd.to_datetime(spy["date"])
            spy = spy.sort_values("date").reset_index(drop=True)
        spy_close = spy["close"].astype(float)

        spy_features = pd.DataFrame(index=spy.index)
        if "date" in spy.columns:
            spy_features["date"] = spy["date"]
        spy_features["spy_return"] = np.log(spy_close / spy_close.shift(1))
        spy_features["spy_vol_20d"] = spy_features["spy_return"].rolling(20).std()

        # Merge on date if available
        if "date" in features.columns and "date" in spy_features.columns:
            features = features.merge(
                spy_features[["date", "spy_return", "spy_vol_20d"]],
                on="date",
                how="left",
            )
        else:
            # Positional alignment fallback
            features["spy_return"] = spy_features["spy_return"].values[: len(features)]
            features["spy_vol_20d"] = spy_features["spy_vol_20d"].values[: len(features)]

    if vix_df is not None and len(vix_df) > 0:
        vix = vix_df.copy()
        if "date" in vix.columns:
            vix["date"] = pd.to_datetime(vix["date"])
            vix = vix.sort_values("date").reset_index(drop=True)
        vix_close = vix["close"].astype(float)

        vix_features = pd.DataFrame(index=vix.index)
        if "date" in vix.columns:
            vix_features["date"] = vix["date"]
        vix_features["vix_level"] = vix_close
        vix_features["vix_change"] = vix_close.pct_change()

        if "date" in features.columns and "date" in vix_features.columns:
            features = features.merge(
                vix_features[["date", "vix_level", "vix_change"]],
                on="date",
                how="left",
            )
        else:
            features["vix_level"] = vix_features["vix_level"].values[: len(features)]
            features["vix_change"] = vix_features["vix_change"].values[: len(features)]

    # Drop NaN rows from rolling window warmup
    feature_cols = get_feature_columns(features)
    features = features.dropna(subset=feature_cols).reset_index(drop=True)

    return features


def get_feature_columns(df: pd.DataFrame) -> list[str]:
    """Return the list of numeric feature column names (excludes 'date')."""
    return [c for c in df.columns if c != "date"]
