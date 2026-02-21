"""
Woden v2 — Regime Detection Tools

4 Claude tool_use tools for HMM regime analysis:
  - train_regime_model: Train/retrain on chosen universe
  - get_regime: Current regime + probabilities for any ticker
  - batch_regime_scan: Regime overview for entire watchlist
  - evaluate_regime_model: Performance metrics + trade backtest

Uses backend.ml.regime_model for all heavy lifting.
"""

import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from backend.config import config

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool schemas (Claude tool_use format)
# ---------------------------------------------------------------------------

TRAIN_REGIME_MODEL_SCHEMA: dict[str, Any] = {
    "name": "train_regime_model",
    "description": (
        "Train or retrain the HMM regime detection model on a set of tickers. "
        "Uses historical OHLCV data from FMP plus SPY and VIX for cross-asset features. "
        "After training, the model classifies market regimes (calm_trend, volatile, "
        "mean_reversion) with calibrated probabilities. Training takes ~10 seconds."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tickers": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Stock tickers to train on (e.g. [\"AAPL\", \"MSFT\", \"NVDA\"]). "
                    "SPY and VIX are included automatically for cross-asset features."
                ),
            },
            "lookback_days": {
                "type": "integer",
                "description": (
                    "Calendar days of history to use (default 504 = ~2 years). "
                    "Use 252 for recent-only training."
                ),
            },
            "n_regimes": {
                "type": "integer",
                "description": (
                    "Number of regime states to detect (default 3). "
                    "3 = calm_trend/mean_reversion/volatile. "
                    "Try 4-5 for finer granularity."
                ),
            },
        },
        "required": ["tickers"],
    },
}

GET_REGIME_SCHEMA: dict[str, Any] = {
    "name": "get_regime",
    "description": (
        "Get the current market regime for a specific ticker. "
        "Returns regime name, probabilities, calibrated confidence, "
        "regime strength, directional bias (% bullish), transition probabilities, "
        "regime duration, and top driving features. "
        "Requires a trained model (use train_regime_model first)."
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

BATCH_REGIME_SCAN_SCHEMA: dict[str, Any] = {
    "name": "batch_regime_scan",
    "description": (
        "Get regime overview for multiple tickers at once. "
        "Returns summary table: ticker, regime, confidence, strength, "
        "directional bias, days in regime. Flags recent regime transitions. "
        "Defaults to watchlist if no tickers provided."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tickers": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Stock tickers to scan. If omitted, reads from watchlist."
                ),
            },
        },
        "required": [],
    },
}

EVALUATE_REGIME_MODEL_SCHEMA: dict[str, Any] = {
    "name": "evaluate_regime_model",
    "description": (
        "Evaluate the trained regime model's performance. "
        "Returns per-regime accuracy, confusion matrix, calibration quality, "
        "rolling 30-day accuracy, regime stability score, and trade backtest. "
        "Honest: recommends retraining if accuracy has degraded."
    ),
    "input_schema": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

REGIME_TOOL_SCHEMAS = [
    TRAIN_REGIME_MODEL_SCHEMA,
    GET_REGIME_SCHEMA,
    BATCH_REGIME_SCAN_SCHEMA,
    EVALUATE_REGIME_MODEL_SCHEMA,
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_watchlist() -> list[str]:
    """Parse ticker symbols from Woden's watchlist.md."""
    watchlist_path = Path(__file__).parent.parent.parent.parent / "data" / "woden_memory" / "watchlist.md"
    if not watchlist_path.exists():
        return []

    tickers = []
    try:
        content = watchlist_path.read_text(encoding="utf-8")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Look for ticker-like patterns: uppercase 1-5 letter words
            # Common formats: "- AAPL", "- AAPL — some note", "AAPL: note"
            if line.startswith("- "):
                line = line[2:].strip()
            if line.startswith("_("):
                continue  # Skip placeholder text
            # First word might be the ticker
            word = line.split()[0].rstrip(":—-–,") if line.split() else ""
            if word.isupper() and 1 <= len(word) <= 5 and word.isalpha():
                tickers.append(word)
    except Exception as e:
        logger.warning(f"Failed to parse watchlist: {e}")

    return tickers


async def _get_features_for_ticker(
    ticker: str,
    data_cache: dict | None = None,
    lookback_days: int = 60,
) -> Any:
    """Load data and extract features for a single ticker."""
    from backend.ml.data_loader import load_ticker_data
    from backend.ml.features import extract_features

    # Load ticker data
    if data_cache and ticker in data_cache:
        df = data_cache[ticker]
    else:
        df = await load_ticker_data(ticker, lookback_days)
    if df is None:
        return None

    # Load SPY and VIX
    if data_cache and "SPY" in data_cache:
        spy_df = data_cache["SPY"]
    else:
        spy_df = await load_ticker_data("SPY", lookback_days)

    if data_cache and "^VIX" in data_cache:
        vix_df = data_cache["^VIX"]
    else:
        vix_df = await load_ticker_data("^VIX", lookback_days)

    features = extract_features(df, spy_df, vix_df)
    if features is None or len(features) == 0:
        return None

    return features


# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------

async def execute_train_regime_model(input: dict) -> dict:
    """Train the HMM regime detection model."""
    from backend.ml.data_loader import load_training_data
    from backend.ml.features import extract_features, get_feature_columns
    from backend.ml.regime_model import RegimeModel

    tickers = [t.upper().strip() for t in input["tickers"]]
    lookback_days = input.get("lookback_days", config.get_int("regime.lookback_days", 504))
    n_regimes = input.get("n_regimes", config.get_int("regime.n_regimes", 3))

    if not tickers:
        return {"error": "No tickers provided for training"}

    # Load data
    try:
        data = await load_training_data(tickers, lookback_days)
    except Exception as e:
        logger.error(f"Data loading failed: {e}")
        return {"error": f"Failed to load training data: {e}"}

    if len(data) < 2:
        return {"error": f"Only loaded {len(data)} tickers — need at least 2 (including SPY)"}

    # Extract features per ticker
    spy_df = data.get("SPY")
    vix_df = data.get("^VIX")

    ticker_features: dict = {}
    for ticker, df in data.items():
        if ticker in ("SPY", "^VIX"):
            continue  # These are cross-asset inputs, not training targets
        try:
            features = extract_features(df, spy_df, vix_df)
            if features is not None and len(features) > 30:
                ticker_features[ticker] = features
        except Exception as e:
            logger.warning(f"Feature extraction failed for {ticker}: {e}")

    if not ticker_features:
        return {"error": "Feature extraction failed for all tickers"}

    # Train model
    model = RegimeModel()
    result = model.train(ticker_features, n_regimes=n_regimes)

    return result


async def execute_get_regime(input: dict) -> dict:
    """Get current regime for a single ticker."""
    from backend.ml.regime_model import RegimeModel, RegimePrediction

    ticker = input["ticker"].upper().strip()

    model = RegimeModel()
    if not model.load():
        return {"error": "No regime model trained. Use train_regime_model first."}

    # Get features for recent 90 days (need enough for rolling windows)
    features = await _get_features_for_ticker(ticker, lookback_days=90)
    if features is None or len(features) == 0:
        return {"error": f"Could not compute features for {ticker}. Check if data is available."}

    prediction = model.predict(features)

    if isinstance(prediction, dict):
        return prediction  # Error dict

    # Convert dataclass to dict
    result = asdict(prediction)
    result["ticker"] = ticker
    return result


async def execute_batch_regime_scan(input: dict) -> dict:
    """Batch regime scan for multiple tickers."""
    from backend.ml.data_loader import load_ticker_data
    from backend.ml.regime_model import RegimeModel
    from backend.ml.features import extract_features

    tickers = input.get("tickers")
    if not tickers:
        tickers = _parse_watchlist()
    if not tickers:
        return {"error": "No tickers provided and watchlist is empty"}

    tickers = [t.upper().strip() for t in tickers]

    model = RegimeModel()
    if not model.load():
        return {"error": "No regime model trained. Use train_regime_model first."}

    # Pre-load SPY and VIX once
    spy_df = await load_ticker_data("SPY", 90)
    vix_df = await load_ticker_data("^VIX", 90)
    data_cache = {"SPY": spy_df, "^VIX": vix_df} if spy_df is not None else {}

    # Extract features for each ticker
    ticker_features: dict = {}
    for ticker in tickers:
        try:
            features = await _get_features_for_ticker(
                ticker, data_cache=data_cache, lookback_days=90
            )
            if features is not None and len(features) > 0:
                ticker_features[ticker] = features
        except Exception as e:
            logger.warning(f"Batch scan: skipping {ticker}: {e}")

    if not ticker_features:
        return {"error": "Could not compute features for any ticker"}

    results = model.predict_batch(ticker_features)

    # Count transitions
    transitions = [r for r in results if r.get("recent_transition")]

    return {
        "count": len(results),
        "recent_transitions": len(transitions),
        "scan": results,
    }


async def execute_evaluate_regime_model(input: dict) -> dict:
    """Evaluate the trained regime model."""
    from backend.ml.data_loader import load_training_data
    from backend.ml.features import extract_features
    from backend.ml.regime_model import RegimeModel, EvalMetrics

    model = RegimeModel()
    if not model.load():
        return {"error": "No regime model trained. Use train_regime_model first."}

    # Get training universe from metadata
    metadata = model._metadata or {}
    training_tickers = metadata.get("tickers_used", [])

    if not training_tickers:
        return {"error": "No training metadata found — model may be corrupted. Retrain."}

    # Load recent data for evaluation (last 90 days)
    try:
        data = await load_training_data(training_tickers, lookback_days=90)
    except Exception as e:
        return {"error": f"Failed to load evaluation data: {e}"}

    spy_df = data.get("SPY")
    vix_df = data.get("^VIX")

    # Concatenate features from all tickers
    all_features = []
    for ticker, df in data.items():
        if ticker in ("SPY", "^VIX"):
            continue
        try:
            features = extract_features(df, spy_df, vix_df)
            if features is not None and len(features) > 0:
                all_features.append(features)
        except Exception:
            pass

    if not all_features:
        return {"error": "Could not compute features for evaluation"}

    import pandas as pd
    combined = pd.concat(all_features, ignore_index=True)

    result = model.evaluate(combined)

    if isinstance(result, dict):
        return result  # Error dict

    result_dict = asdict(result)

    # Add degradation warning
    threshold = config.get_float("regime.retrain_trigger_accuracy", 0.55)
    rolling = result.rolling_30d_accuracy
    if rolling is not None and rolling < threshold:
        result_dict["warning"] = (
            f"Model performance degraded (rolling 30d stability: {rolling:.1%}, "
            f"threshold: {threshold:.0%}). Recommend retraining with train_regime_model."
        )

    return result_dict


# ---------------------------------------------------------------------------
# Executor map
# ---------------------------------------------------------------------------

REGIME_TOOL_EXECUTORS: dict[str, Any] = {
    "train_regime_model": execute_train_regime_model,
    "get_regime": execute_get_regime,
    "batch_regime_scan": execute_batch_regime_scan,
    "evaluate_regime_model": execute_evaluate_regime_model,
}
