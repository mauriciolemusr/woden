"""
Woden v2.8 — Calibration Logger

Tracks MC probability predictions vs actual outcomes.
Computes Brier score after sufficient data (10+ resolved).

Flow:
1. signal_score runs MC → stage_prediction()
2. approval_gate approves → commit_staged_prediction()
3. eod_review detects closed position → resolve_predictions()
4. weekend_research reads → compute_brier_report()
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CALIBRATION_PATH = Path(__file__).parent.parent.parent / "data" / "calibration_log.json"

# Module-level staging area: ticker → prediction data
_staged: dict[str, dict] = {}


def _load_log() -> list[dict]:
    if not CALIBRATION_PATH.exists():
        return []
    try:
        data = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def _save_log(entries: list[dict]) -> None:
    CALIBRATION_PATH.parent.mkdir(parents=True, exist_ok=True)
    CALIBRATION_PATH.write_text(json.dumps(entries, indent=2, default=str), encoding="utf-8")


def stage_prediction(
    ticker: str,
    p_target: float,
    entry: float,
    stop: float,
    target: float,
    side: str,
) -> None:
    """Stage a prediction for later commit (on trade approval)."""
    _staged[ticker.upper()] = {
        "ticker": ticker.upper(),
        "p_target": p_target,
        "entry": entry,
        "stop": stop,
        "target": target,
        "side": side,
        "staged_at": datetime.now(timezone.utc).isoformat(),
    }


def commit_staged_prediction(ticker: str) -> str | None:
    """Move staged prediction to calibration log. Returns prediction_id or None."""
    ticker = ticker.upper()
    staged = _staged.pop(ticker, None)
    if not staged:
        return None

    prediction_id = str(uuid.uuid4())[:8]
    entry = {
        "id": prediction_id,
        **staged,
        "committed_at": datetime.now(timezone.utc).isoformat(),
        "outcome": None,
        "resolved_at": None,
    }

    log = _load_log()
    log.append(entry)
    _save_log(log)
    logger.info(f"Calibration: committed prediction {prediction_id} for {ticker} (p_target={staged['p_target']:.2f})")
    return prediction_id


def log_prediction(
    ticker: str,
    p_target: float,
    entry: float,
    stop: float,
    target: float,
    side: str,
) -> str:
    """Directly append a prediction (bypass staging). Returns prediction_id."""
    prediction_id = str(uuid.uuid4())[:8]
    entry_dict = {
        "id": prediction_id,
        "ticker": ticker.upper(),
        "p_target": p_target,
        "entry": entry,
        "stop": stop,
        "target": target,
        "side": side,
        "staged_at": datetime.now(timezone.utc).isoformat(),
        "committed_at": datetime.now(timezone.utc).isoformat(),
        "outcome": None,
        "resolved_at": None,
    }
    log = _load_log()
    log.append(entry_dict)
    _save_log(log)
    return prediction_id


def resolve_predictions(closed_tickers: list[str], outcomes: dict[str, str]) -> int:
    """
    Resolve open predictions for closed tickers.

    Args:
        closed_tickers: Tickers whose positions were closed.
        outcomes: {ticker: 'target_hit' | 'stopped_out' | 'timeout'}

    Returns:
        Count of predictions resolved.
    """
    log = _load_log()
    resolved_count = 0

    for entry in log:
        if entry.get("outcome") is not None:
            continue
        ticker = entry.get("ticker", "")
        if ticker in [t.upper() for t in closed_tickers]:
            outcome = outcomes.get(ticker, "timeout")
            entry["outcome"] = outcome
            entry["resolved_at"] = datetime.now(timezone.utc).isoformat()
            resolved_count += 1

    if resolved_count > 0:
        _save_log(log)
        logger.info(f"Calibration: resolved {resolved_count} predictions")

    return resolved_count


def auto_resolve_from_prices(
    open_predictions: list[dict],
    positions: list[dict],
) -> int:
    """
    Auto-resolve predictions for tickers no longer in positions.
    Infers outcome from last price vs entry/stop/target.
    """
    position_tickers = {p.get("symbol", "").upper() for p in positions}
    log = _load_log()
    resolved_count = 0

    for entry in log:
        if entry.get("outcome") is not None:
            continue
        ticker = entry.get("ticker", "")
        if ticker and ticker not in position_tickers:
            # Position closed — infer outcome
            # We don't have the exit price, so mark as timeout
            # The eod_review cycle can provide precise outcomes via resolve_predictions
            entry["outcome"] = "timeout"
            entry["resolved_at"] = datetime.now(timezone.utc).isoformat()
            resolved_count += 1

    if resolved_count > 0:
        _save_log(log)

    return resolved_count


def compute_brier_report(lookback_days: int = 90) -> dict[str, Any] | None:
    """
    Compute Brier score and calibration metrics.

    Returns None if < 10 resolved predictions.

    Brier mapping: target_hit → 1.0, stopped_out → 0.0, timeout → 0.5
    """
    log = _load_log()
    cutoff = datetime.now(timezone.utc).timestamp() - lookback_days * 86400

    resolved = []
    for entry in log:
        if entry.get("outcome") is None:
            continue
        committed_at = entry.get("committed_at", "")
        try:
            ts = datetime.fromisoformat(committed_at.replace("Z", "+00:00")).timestamp()
        except Exception:
            continue
        if ts >= cutoff:
            resolved.append(entry)

    if len(resolved) < 10:
        return None

    outcome_map = {"target_hit": 1.0, "stopped_out": 0.0, "timeout": 0.5}
    brier_sum = 0.0
    calibration_buckets: dict[str, dict] = {
        "0-20%": {"predicted_sum": 0, "actual_sum": 0, "count": 0},
        "20-40%": {"predicted_sum": 0, "actual_sum": 0, "count": 0},
        "40-60%": {"predicted_sum": 0, "actual_sum": 0, "count": 0},
        "60-80%": {"predicted_sum": 0, "actual_sum": 0, "count": 0},
        "80-100%": {"predicted_sum": 0, "actual_sum": 0, "count": 0},
    }

    for entry in resolved:
        p = entry.get("p_target", 0.5)
        actual = outcome_map.get(entry["outcome"], 0.5)
        brier_sum += (p - actual) ** 2

        # Bucket
        if p < 0.2:
            bucket = "0-20%"
        elif p < 0.4:
            bucket = "20-40%"
        elif p < 0.6:
            bucket = "40-60%"
        elif p < 0.8:
            bucket = "60-80%"
        else:
            bucket = "80-100%"

        calibration_buckets[bucket]["predicted_sum"] += p
        calibration_buckets[bucket]["actual_sum"] += actual
        calibration_buckets[bucket]["count"] += 1

    n = len(resolved)
    brier_score = brier_sum / n

    # Calibration curve
    calibration_curve = {}
    overconfidence_sum = 0.0
    overconfidence_count = 0
    for bucket, data in calibration_buckets.items():
        if data["count"] > 0:
            avg_predicted = data["predicted_sum"] / data["count"]
            avg_actual = data["actual_sum"] / data["count"]
            calibration_curve[bucket] = {
                "avg_predicted": round(avg_predicted, 3),
                "avg_actual": round(avg_actual, 3),
                "count": data["count"],
            }
            overconfidence_sum += avg_predicted - avg_actual
            overconfidence_count += 1

    overconfidence_bias = round(overconfidence_sum / overconfidence_count, 3) if overconfidence_count > 0 else 0

    return {
        "brier_score": round(brier_score, 4),
        "calibration_curve": calibration_curve,
        "overconfidence_bias": overconfidence_bias,
        "n_resolved": n,
        "lookback_days": lookback_days,
        "interpretation": (
            "Perfect=0.0, Random=0.25. "
            + ("Well calibrated." if brier_score < 0.15 else
               "Moderate calibration." if brier_score < 0.22 else
               "Poor calibration — predictions need adjustment.")
        ),
    }
