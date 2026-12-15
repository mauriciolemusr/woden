"""
Woden v2.8 — Block Bootstrap Monte Carlo Engine

Simulates trade outcomes via block-bootstrapped empirical returns.
No parametric assumptions. Preserves vol clustering via 5-day blocks.

Used as 7th signal_score component in conviction.py.
"""

import logging
import math

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def simulate_trade(
    ohlcv_df: pd.DataFrame,
    current_price: float,
    entry: float,
    stop: float,
    target: float,
    side: str = "long",
    days_to_hold: int = 30,
    regime_vol_multiplier: float = 1.0,
    earnings_day_indices: list[int] | None = None,
    n_paths: int = 50_000,
) -> dict:
    """
    Block bootstrap Monte Carlo simulation for a proposed trade.

    Args:
        ohlcv_df: Historical OHLCV DataFrame with 'close' column.
        current_price: Live quote price (NOT cached close).
        entry: Planned entry price.
        stop: Stop loss level.
        target: Price target.
        side: "long" or "short".
        days_to_hold: Max holding period in trading days.
        regime_vol_multiplier: Scale returns by regime (0.8 calm, 1.0 base, 1.5 volatile).
        earnings_day_indices: Which sim days have earnings (inflated vol).
        n_paths: Number of simulation paths.

    Returns:
        Dict with p_target, p_stop, p_timeout, expected_r_multiple, etc.
    """
    # Extract daily log returns
    closes = ohlcv_df["close"].dropna().values.astype(np.float64)
    if len(closes) < 60:
        return {"error": "Insufficient price history (need 60+ days)"}

    log_returns = np.diff(np.log(closes))
    n_returns = len(log_returns)

    # Identify earnings-day returns (top 8 absolute moves as proxy)
    earnings_returns = None
    if earnings_day_indices:
        abs_rets = np.abs(log_returns)
        top_indices = np.argsort(abs_rets)[-min(16, n_returns):]  # top 16 moves ≈ 8 quarters * 2
        earnings_returns = log_returns[top_indices]

    # Block bootstrap parameters
    block_size = 5
    n_blocks = math.ceil(days_to_hold / block_size)

    # --- Stratified sampling setup (10 strata on first block) ---
    n_strata = 10
    paths_per_stratum = n_paths // n_strata
    n_paths_actual = paths_per_stratum * n_strata  # round to exact multiple

    # Half paths for antithetic (pair each path with negated returns)
    n_half = n_paths_actual // 2

    # Pre-generate block start indices
    max_start = n_returns - block_size
    if max_start < 1:
        return {"error": "Insufficient history for block bootstrap"}

    # Stratified first-block indices
    stratum_edges = np.linspace(0, max_start, n_strata + 1, dtype=int)

    rng = np.random.default_rng(42)

    # Build return matrix: (n_half, days_to_hold)
    all_returns = np.empty((n_half, days_to_hold), dtype=np.float64)

    for i in range(n_half):
        stratum = i % n_strata
        path_returns = np.empty(0)

        for b in range(n_blocks):
            if b == 0:
                # Stratified first block
                lo, hi = stratum_edges[stratum], stratum_edges[stratum + 1]
                start = rng.integers(max(lo, 0), max(hi, 1))
            else:
                start = rng.integers(0, max_start + 1)

            block = log_returns[start : start + block_size]
            path_returns = np.concatenate([path_returns, block])

        all_returns[i] = path_returns[:days_to_hold]

    # Apply regime vol scaling
    if regime_vol_multiplier != 1.0:
        all_returns *= regime_vol_multiplier

    # Earnings vol inflation
    if earnings_returns is not None and earnings_day_indices:
        for day_idx in earnings_day_indices:
            if 0 <= day_idx < days_to_hold:
                earn_draws = rng.choice(earnings_returns, size=n_half)
                all_returns[:, day_idx] = earn_draws

    # Antithetic: stack original + negated
    antithetic_returns = np.vstack([all_returns, -all_returns])  # (n_paths_actual, days_to_hold)

    # Simulate price paths
    cum_log_returns = np.cumsum(antithetic_returns, axis=1)
    price_paths = current_price * np.exp(cum_log_returns)  # (n_paths_actual, days_to_hold)

    # Evaluate outcomes
    is_long = side == "long"
    n_total = n_paths_actual
    target_hit = np.zeros(n_total, dtype=bool)
    stop_hit = np.zeros(n_total, dtype=bool)
    days_to_target = np.full(n_total, days_to_hold, dtype=int)
    days_to_stop = np.full(n_total, days_to_hold, dtype=int)

    for d in range(days_to_hold):
        prices = price_paths[:, d]

        if is_long:
            hit_target = (~target_hit) & (~stop_hit) & (prices >= target)
            hit_stop = (~target_hit) & (~stop_hit) & (prices <= stop)
        else:
            hit_target = (~target_hit) & (~stop_hit) & (prices <= target)
            hit_stop = (~target_hit) & (~stop_hit) & (prices >= stop)

        target_hit |= hit_target
        stop_hit |= hit_stop
        days_to_target[hit_target] = d + 1
        days_to_stop[hit_stop] = d + 1

    timeout = (~target_hit) & (~stop_hit)

    p_target = float(target_hit.sum() / n_total)
    p_stop = float(stop_hit.sum() / n_total)
    p_timeout = float(timeout.sum() / n_total)

    # Expected R-multiple
    risk = abs(entry - stop)
    reward = abs(target - entry)
    r_ratio = reward / risk if risk > 0 else 0

    # Weighted expected R
    # target hit = +R, stop hit = -1R, timeout = use terminal price
    timeout_mask = timeout
    terminal_prices = price_paths[:, -1]
    if is_long:
        timeout_r = np.where(timeout_mask, (terminal_prices - entry) / risk if risk > 0 else 0, 0)
    else:
        timeout_r = np.where(timeout_mask, (entry - terminal_prices) / risk if risk > 0 else 0, 0)

    expected_r = (
        p_target * r_ratio
        + p_stop * (-1.0)
        + float(timeout_r.sum() / n_total)
    )

    # Median days
    med_days_target = int(np.median(days_to_target[target_hit])) if target_hit.any() else None
    med_days_stop = int(np.median(days_to_stop[stop_hit])) if stop_hit.any() else None

    # 95% CI on terminal price
    ci_95 = [round(float(np.percentile(terminal_prices, 2.5)), 2),
             round(float(np.percentile(terminal_prices, 97.5)), 2)]

    # Standard error on p_target (binomial)
    se_p_target = math.sqrt(p_target * (1 - p_target) / n_total) if n_total > 0 else 0

    # Annualized vol from returns
    daily_vol = float(np.std(log_returns))
    vol_annualized = round(daily_vol * math.sqrt(252), 4)

    return {
        "p_target": round(p_target, 4),
        "p_stop": round(p_stop, 4),
        "p_timeout": round(p_timeout, 4),
        "expected_r_multiple": round(expected_r, 3),
        "median_days_to_target": med_days_target,
        "median_days_to_stop": med_days_stop,
        "ci_95_terminal": ci_95,
        "se_p_target": round(se_p_target, 4),
        "vol_annualized": vol_annualized,
        "earnings_in_window": bool(earnings_day_indices),
        "n_paths": n_total,
    }
