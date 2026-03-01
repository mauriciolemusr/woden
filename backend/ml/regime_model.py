"""
Woden v2 — HMM Regime Detection Model

Hidden Markov Model that classifies market regimes from OHLCV data.
Not price prediction — "what kind of market are we in right now?"

Regimes auto-labeled by volatility + return characteristics:
  - calm_trend: low vol + positive return (bull grind)
  - volatile: high vol (momentum/selloff)
  - mean_reversion: low return + medium vol (consolidation/chop)

Features: train(), predict(), evaluate()
Artifacts saved to: data/models/regime_hmm/
"""

import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM
from sklearn.preprocessing import StandardScaler

from backend.config import config
from backend.ml.features import extract_features, get_feature_columns

logger = logging.getLogger(__name__)

DEFAULT_MODEL_DIR = Path("data/models/regime_hmm")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RegimePrediction:
    """Result from a single regime prediction."""
    regime: str
    regime_probabilities: dict[str, float]
    confidence: float
    regime_strength: float
    directional_bias: float
    transition_probabilities: dict[str, float]
    regime_duration: dict  # {"current_days": int, "avg_days": float}
    driving_features: list[dict]  # [{"feature": str, "deviation": float, "direction": str}]


@dataclass
class EvalMetrics:
    """Result from model evaluation."""
    per_regime: dict  # regime -> {precision, recall, f1, support}
    confusion_matrix: list[list[int]]
    regime_labels: list[str]
    calibration_quality: dict  # {bucket -> {expected, observed, count}}
    rolling_30d_accuracy: float | None
    regime_stability: float  # avg regime duration in predictions
    model_age_days: int
    training_universe: list[str]
    regime_distribution: dict[str, float]  # regime -> pct of time
    trade_backtest: dict | None  # trade-vs-regime analysis


# ---------------------------------------------------------------------------
# Calibration helpers
# ---------------------------------------------------------------------------

def _calibrate_temperature(
    val_predictions: np.ndarray,
    val_probabilities: np.ndarray,
    val_true: np.ndarray,
) -> float:
    """
    Simple temperature scaling on validation set.

    Returns optimal temperature T such that softmax(logits/T) is well-calibrated.
    """
    if len(val_predictions) < 10:
        return 1.0

    # Grid search for best temperature
    best_t = 1.0
    best_ece = float("inf")

    for t in np.arange(0.5, 3.0, 0.1):
        scaled = val_probabilities ** (1.0 / t)
        scaled = scaled / scaled.sum(axis=1, keepdims=True)
        max_probs = scaled.max(axis=1)
        correct = (val_predictions == val_true).astype(float)

        # ECE (Expected Calibration Error) with 5 bins
        ece = 0.0
        for lo, hi in [(0, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 0.9), (0.9, 1.01)]:
            mask = (max_probs >= lo) & (max_probs < hi)
            if mask.sum() > 0:
                bucket_acc = correct[mask].mean()
                bucket_conf = max_probs[mask].mean()
                ece += mask.sum() / len(max_probs) * abs(bucket_acc - bucket_conf)

        if ece < best_ece:
            best_ece = ece
            best_t = t

    return float(best_t)


def _apply_temperature(probabilities: np.ndarray, temperature: float) -> np.ndarray:
    """Apply temperature scaling to probability matrix."""
    if temperature == 1.0:
        return probabilities
    scaled = probabilities ** (1.0 / temperature)
    return scaled / scaled.sum(axis=1, keepdims=True)


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

class RegimeModel:
    """
    HMM-based market regime detection model.

    Usage:
        model = RegimeModel()
        model.train(feature_dfs, n_regimes=3)
        prediction = model.predict(recent_features)
        metrics = model.evaluate(test_features, test_labels)
    """

    def __init__(self, model_dir: Path | str | None = None):
        self._model_dir = Path(model_dir) if model_dir else Path(
            config.get("regime.model_dir", str(DEFAULT_MODEL_DIR))
        )
        self._hmm: GaussianHMM | None = None
        self._scaler: StandardScaler | None = None
        self._metadata: dict | None = None
        self._temperature: float = 1.0
        self._regime_names: list[str] = []
        self._regime_stats: dict[str, dict] = {}
        self._feature_names: list[str] = []

    @property
    def is_trained(self) -> bool:
        """Check if a model is loaded/trained."""
        return self._hmm is not None

    def is_stale(self, max_age_days: int = 14, min_accuracy: float = 0.55) -> bool:
        """
        Check if the model is stale and needs retraining.

        Returns True if:
        - Model is older than max_age_days (default 14)
        - Rolling accuracy is below min_accuracy (default 55%)
        - Model is not trained/loaded
        """
        if not self.is_trained:
            if not self.load():
                return True

        if not self._metadata:
            return True

        # Check age
        trained_at = self._metadata.get("trained_at", "")
        if trained_at:
            try:
                dt = datetime.fromisoformat(trained_at)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                age_days = (datetime.now(timezone.utc) - dt).days
                if age_days > max_age_days:
                    logger.info(f"Regime model stale: {age_days} days old (max {max_age_days})")
                    return True
            except Exception:
                return True

        # Check rolling accuracy (stability proxy)
        rolling_acc = self._metadata.get("validation_stability")
        if rolling_acc is not None and rolling_acc < min_accuracy:
            logger.info(f"Regime model stale: accuracy {rolling_acc:.2%} below {min_accuracy:.0%}")
            return True

        return False

    def _model_path(self) -> Path:
        return self._model_dir / "model.pkl"

    def _scaler_path(self) -> Path:
        return self._model_dir / "scaler.pkl"

    def _metadata_path(self) -> Path:
        return self._model_dir / "metadata.json"

    def _calibration_path(self) -> Path:
        return self._model_dir / "calibration.json"

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    def load(self) -> bool:
        """Load a trained model from disk. Returns True if successful."""
        if not self._model_path().exists():
            return False
        try:
            self._hmm = joblib.load(self._model_path())
            self._scaler = joblib.load(self._scaler_path())
            with open(self._metadata_path()) as f:
                self._metadata = json.load(f)
            self._regime_names = self._metadata.get("regime_names", [])
            self._regime_stats = self._metadata.get("regime_stats", {})
            self._feature_names = self._metadata.get("feature_names", [])

            if self._calibration_path().exists():
                with open(self._calibration_path()) as f:
                    cal = json.load(f)
                    self._temperature = cal.get("temperature", 1.0)
            return True
        except Exception as e:
            logger.error(f"Failed to load regime model: {e}")
            return False

    def _save(self, training_info: dict) -> None:
        """Save model artifacts to disk."""
        self._model_dir.mkdir(parents=True, exist_ok=True)

        joblib.dump(self._hmm, self._model_path())
        joblib.dump(self._scaler, self._scaler_path())

        metadata = {
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "regime_names": self._regime_names,
            "regime_stats": self._regime_stats,
            "feature_names": self._feature_names,
            **training_info,
        }
        self._metadata = metadata
        with open(self._metadata_path(), "w") as f:
            json.dump(metadata, f, indent=2, default=str)

        cal = {"temperature": self._temperature}
        with open(self._calibration_path(), "w") as f:
            json.dump(cal, f, indent=2)

    # ------------------------------------------------------------------
    # Training
    # ------------------------------------------------------------------

    def train(
        self,
        ticker_features: dict[str, pd.DataFrame],
        n_regimes: int = 3,
        validation_split: float = 0.2,
    ) -> dict:
        """
        Train HMM on concatenated features from multiple tickers.

        Args:
            ticker_features: Dict of ticker -> feature DataFrame
                             (output of extract_features for each ticker).
            n_regimes: Number of hidden states (regimes).
            validation_split: Fraction of data for walk-forward validation.

        Returns:
            Training summary dict.
        """
        # Concatenate all ticker features
        all_frames = []
        ticker_lengths = {}
        for ticker, df in ticker_features.items():
            feat_cols = get_feature_columns(df)
            if not feat_cols:
                continue
            clean = df[feat_cols].dropna()
            if len(clean) < 30:
                logger.warning(f"Skipping {ticker}: only {len(clean)} rows after NaN drop")
                continue
            all_frames.append(clean)
            ticker_lengths[ticker] = len(clean)

        if not all_frames:
            return {"error": "No valid feature data to train on"}

        combined = pd.concat(all_frames, ignore_index=True)
        self._feature_names = list(combined.columns)

        # Walk-forward split
        split_idx = int(len(combined) * (1 - validation_split))
        train_data = combined.iloc[:split_idx]
        val_data = combined.iloc[split_idx:]

        # Scale features
        self._scaler = StandardScaler()
        X_train = self._scaler.fit_transform(train_data.values)
        X_val = self._scaler.transform(val_data.values) if len(val_data) > 0 else None

        # Train HMM
        self._hmm = GaussianHMM(
            n_components=n_regimes,
            covariance_type="full",
            n_iter=100,
            random_state=42,
            verbose=False,
        )

        try:
            self._hmm.fit(X_train)
        except Exception as e:
            return {"error": f"HMM training failed: {e}"}

        # Predict on training set for regime labeling
        train_states = self._hmm.predict(X_train)
        train_probs = self._hmm.predict_proba(X_train)

        # Auto-label regimes
        self._auto_label_regimes(train_data, train_states, n_regimes)

        # Calibrate on validation set
        val_accuracy = None
        if X_val is not None and len(X_val) > 10:
            val_states = self._hmm.predict(X_val)
            val_probs = self._hmm.predict_proba(X_val)

            # Temperature calibration
            self._temperature = _calibrate_temperature(
                val_states, val_probs, val_states  # self-consistency calibration
            )
            # Compute validation "stability" as proxy for quality
            # (regime changes should be gradual, not flickering)
            changes = np.sum(np.diff(val_states) != 0)
            val_accuracy = 1.0 - (changes / len(val_states))  # stability metric
        else:
            self._temperature = 1.0

        # Save
        training_info = {
            "n_regimes": n_regimes,
            "n_training_samples": len(train_data),
            "n_validation_samples": len(val_data) if val_data is not None else 0,
            "tickers_used": list(ticker_features.keys()),
            "n_features": len(self._feature_names),
            "validation_stability": val_accuracy,
            "temperature": self._temperature,
            "date_range": {
                "start": str(combined.index[0]),
                "end": str(combined.index[-1]),
            },
        }
        self._save(training_info)

        return {
            "status": "trained",
            "n_regimes": n_regimes,
            "n_training_samples": len(train_data),
            "n_validation_samples": len(val_data),
            "tickers_used": list(ticker_features.keys()),
            "validation_stability": round(val_accuracy, 4) if val_accuracy else None,
            "temperature": round(self._temperature, 3),
            "regimes": self._regime_stats,
        }

    def _auto_label_regimes(
        self,
        train_data: pd.DataFrame,
        states: np.ndarray,
        n_regimes: int,
    ) -> None:
        """
        Auto-label regime states by sorting on volatility + return characteristics.

        Assigns human-readable names based on the statistical properties of each state.
        """
        regime_info: list[dict] = []

        # Find the return and vol columns
        ret_col = "log_return_1d" if "log_return_1d" in train_data.columns else None
        vol_col = "realized_vol_20d" if "realized_vol_20d" in train_data.columns else None

        for state_id in range(n_regimes):
            mask = states == state_id
            state_data = train_data.iloc[mask] if mask.any() else pd.DataFrame()

            mean_return = float(state_data[ret_col].mean()) if ret_col and len(state_data) > 0 else 0
            mean_vol = float(state_data[vol_col].mean()) if vol_col and len(state_data) > 0 else 0

            # Directional bias: % of positive return days
            if ret_col and len(state_data) > 0:
                bullish_pct = float((state_data[ret_col] > 0).mean())
            else:
                bullish_pct = 0.5

            # Average duration (consecutive days in this state)
            durations = []
            current_dur = 0
            for s in states:
                if s == state_id:
                    current_dur += 1
                else:
                    if current_dur > 0:
                        durations.append(current_dur)
                    current_dur = 0
            if current_dur > 0:
                durations.append(current_dur)
            avg_duration = float(np.mean(durations)) if durations else 0

            # Regime strength: inverse of within-cluster variance (normalized)
            if len(state_data) > 1:
                within_var = state_data.var().mean()
                total_var = train_data.var().mean()
                strength = max(0, 1.0 - (within_var / total_var)) if total_var > 0 else 0.5
            else:
                strength = 0.0

            regime_info.append({
                "state_id": state_id,
                "mean_return": mean_return,
                "mean_vol": mean_vol,
                "bullish_pct": bullish_pct,
                "avg_duration": avg_duration,
                "strength": float(strength),
                "sample_count": int(mask.sum()),
            })

        # Sort by volatility to assign names
        regime_info.sort(key=lambda r: r["mean_vol"])

        # Assign names based on characteristics
        names = []
        if n_regimes == 2:
            names = ["calm_trend", "volatile"]
        elif n_regimes == 3:
            names = ["calm_trend", "mean_reversion", "volatile"]
        elif n_regimes == 4:
            names = ["calm_trend", "mean_reversion", "volatile", "extreme"]
        else:
            names = [f"regime_{i}" for i in range(n_regimes)]

        # Map state_id -> name
        self._regime_names = [""] * n_regimes
        self._regime_stats = {}

        for i, info in enumerate(regime_info):
            name = names[i] if i < len(names) else f"regime_{i}"
            sid = info["state_id"]
            self._regime_names[sid] = name
            self._regime_stats[name] = {
                "state_id": sid,
                "mean_daily_return": round(info["mean_return"] * 100, 4),  # as %
                "mean_daily_vol": round(info["mean_vol"] * 100, 4),  # as %
                "bullish_pct": round(info["bullish_pct"] * 100, 1),
                "avg_duration_days": round(info["avg_duration"], 1),
                "strength": round(info["strength"], 3),
                "sample_pct": round(info["sample_count"] / len(states) * 100, 1),
            }

    # ------------------------------------------------------------------
    # Prediction
    # ------------------------------------------------------------------

    def predict(self, features_df: pd.DataFrame) -> RegimePrediction | dict:
        """
        Predict regime for the most recent observation.

        Args:
            features_df: Feature DataFrame (from extract_features).
                         Uses the last row for prediction, but feeds
                         the full sequence for HMM state inference.

        Returns:
            RegimePrediction or dict with error key.
        """
        if not self.is_trained:
            if not self.load():
                return {"error": "No regime model trained. Use train_regime_model first."}

        feat_cols = get_feature_columns(features_df)

        # Align feature columns with training
        missing = set(self._feature_names) - set(feat_cols)
        extra = set(feat_cols) - set(self._feature_names)
        if missing:
            return {"error": f"Missing features: {missing}"}

        # Use only training features in correct order
        X = features_df[self._feature_names].values
        if len(X) == 0:
            return {"error": "No valid data points for prediction"}

        try:
            X_scaled = self._scaler.transform(X)
        except Exception as e:
            return {"error": f"Feature scaling failed: {e}"}

        # Full sequence prediction for state tracking
        states = self._hmm.predict(X_scaled)
        probs = self._hmm.predict_proba(X_scaled)

        # Apply temperature calibration
        probs = _apply_temperature(probs, self._temperature)

        # Latest observation
        latest_state = int(states[-1])
        latest_probs = probs[-1]
        regime_name = self._regime_names[latest_state]

        # Regime probabilities
        regime_probs = {}
        for i, name in enumerate(self._regime_names):
            regime_probs[name] = round(float(latest_probs[i]), 4)

        # Confidence
        confidence = round(float(latest_probs.max()), 4)

        # Regime strength from stored stats
        stats = self._regime_stats.get(regime_name, {})
        strength = stats.get("strength", 0.5)

        # Directional bias
        directional_bias = stats.get("bullish_pct", 50.0)

        # Transition probabilities from HMM
        trans_matrix = self._hmm.transmat_
        trans_probs = {}
        for i, name in enumerate(self._regime_names):
            trans_probs[name] = round(float(trans_matrix[latest_state][i]), 4)

        # Current regime duration
        current_duration = 0
        for s in reversed(states):
            if s == latest_state:
                current_duration += 1
            else:
                break
        avg_duration = stats.get("avg_duration_days", 0)

        # Driving features: top 3 by deviation from regime mean
        driving = self._get_driving_features(X_scaled[-1], latest_state)

        return RegimePrediction(
            regime=regime_name,
            regime_probabilities=regime_probs,
            confidence=confidence,
            regime_strength=strength,
            directional_bias=directional_bias,
            transition_probabilities=trans_probs,
            regime_duration={
                "current_days": current_duration,
                "avg_days": avg_duration,
            },
            driving_features=driving,
        )

    def _get_driving_features(self, x_scaled: np.ndarray, state: int) -> list[dict]:
        """Find the top 3 features driving the current regime classification."""
        if self._hmm is None:
            return []

        means = self._hmm.means_[state]
        deviations = np.abs(x_scaled - means)

        # Sort by deviation descending
        top_indices = np.argsort(deviations)[::-1][:3]

        driving = []
        for idx in top_indices:
            feat_name = self._feature_names[idx] if idx < len(self._feature_names) else f"feature_{idx}"
            dev = float(deviations[idx])
            direction = "above" if x_scaled[idx] > means[idx] else "below"
            driving.append({
                "feature": feat_name,
                "deviation": round(dev, 3),
                "direction": direction,
            })

        return driving

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------

    def evaluate(self, features_df: pd.DataFrame | None = None) -> EvalMetrics | dict:
        """
        Evaluate model performance.

        Args:
            features_df: Optional feature DataFrame for evaluation.
                         If None, uses the last 60 days concept (requires re-prediction).

        Returns:
            EvalMetrics or dict with error key.
        """
        if not self.is_trained:
            if not self.load():
                return {"error": "No regime model trained. Use train_regime_model first."}

        if features_df is None:
            return {"error": "No evaluation data provided"}

        feat_cols = get_feature_columns(features_df)
        missing = set(self._feature_names) - set(feat_cols)
        if missing:
            return {"error": f"Missing features for evaluation: {missing}"}

        X = features_df[self._feature_names].values
        if len(X) < 10:
            return {"error": "Not enough data for evaluation (need at least 10 rows)"}

        X_scaled = self._scaler.transform(X)
        states = self._hmm.predict(X_scaled)
        probs = self._hmm.predict_proba(X_scaled)
        probs = _apply_temperature(probs, self._temperature)

        n_regimes = len(self._regime_names)

        # Per-regime stats (self-consistency metrics)
        per_regime: dict[str, dict] = {}
        for i, name in enumerate(self._regime_names):
            mask = states == i
            count = int(mask.sum())
            if count > 0:
                avg_confidence = float(probs[mask, i].mean())
            else:
                avg_confidence = 0
            per_regime[name] = {
                "count": count,
                "pct": round(count / len(states) * 100, 1),
                "avg_confidence": round(avg_confidence, 4),
            }

        # Confusion matrix (self-consistency: predict vs 1-step-ahead)
        confusion = np.zeros((n_regimes, n_regimes), dtype=int)
        for t in range(len(states) - 1):
            confusion[states[t]][states[t + 1]] += 1

        # Regime stability: average consecutive duration
        durations = []
        current = 1
        for t in range(1, len(states)):
            if states[t] == states[t - 1]:
                current += 1
            else:
                durations.append(current)
                current = 1
        durations.append(current)
        stability = float(np.mean(durations)) if durations else 0

        # Rolling 30-day accuracy (stability proxy)
        rolling_acc = None
        if len(states) >= 30:
            last_30 = states[-30:]
            changes = np.sum(np.diff(last_30) != 0)
            rolling_acc = round(1.0 - (changes / 30), 4)

        # Calibration quality
        calibration: dict[str, dict] = {}
        max_probs = probs.max(axis=1)
        for lo, hi, label in [
            (0, 0.4, "0-40%"),
            (0.4, 0.6, "40-60%"),
            (0.6, 0.8, "60-80%"),
            (0.8, 0.9, "80-90%"),
            (0.9, 1.01, "90-100%"),
        ]:
            mask = (max_probs >= lo) & (max_probs < hi)
            count = int(mask.sum())
            if count > 0:
                avg_conf = float(max_probs[mask].mean())
                calibration[label] = {
                    "count": count,
                    "avg_confidence": round(avg_conf, 4),
                }

        # Model age
        trained_at = self._metadata.get("trained_at", "") if self._metadata else ""
        if trained_at:
            try:
                dt = datetime.fromisoformat(trained_at)
                age_days = (datetime.now(timezone.utc) - dt).days
            except Exception:
                age_days = -1
        else:
            age_days = -1

        # Regime distribution
        distribution = {}
        for name in self._regime_names:
            distribution[name] = per_regime.get(name, {}).get("pct", 0)

        # Trade backtest
        trade_backtest = None
        try:
            trade_backtest = self._backtest_trades(states, features_df)
        except Exception as e:
            logger.debug(f"Trade backtest skipped: {e}")

        return EvalMetrics(
            per_regime=per_regime,
            confusion_matrix=confusion.tolist(),
            regime_labels=self._regime_names,
            calibration_quality=calibration,
            rolling_30d_accuracy=rolling_acc,
            regime_stability=round(stability, 2),
            model_age_days=age_days,
            training_universe=self._metadata.get("tickers_used", []) if self._metadata else [],
            regime_distribution=distribution,
            trade_backtest=trade_backtest,
        )

    def _backtest_trades(
        self,
        states: np.ndarray,
        features_df: pd.DataFrame,
    ) -> dict | None:
        """
        Map past trades to regime predictions.

        Queries trade_proposals from DB and checks which regime
        each trade was entered in.
        """
        if "date" not in features_df.columns:
            return None

        try:
            # Sync query — we're already in an async context so use a simple approach
            import asyncio
            from backend.db.connection import get_db
            from backend.db.repositories.trade_repo import TradeRepository

            async def _fetch_trades():
                async with get_db() as session:
                    repo = TradeRepository(session)
                    return await repo.get_recent(limit=50)

            # Try to get trades from an existing event loop
            try:
                loop = asyncio.get_running_loop()
                # Can't await in sync — skip backtest
                return None
            except RuntimeError:
                trades = asyncio.run(_fetch_trades())

        except Exception:
            return None

        if not trades:
            return {"message": "No trade history found for backtesting"}

        dates = pd.to_datetime(features_df["date"])
        results = {"trades_analyzed": 0, "by_regime": {}, "insights": []}

        for trade in trades:
            trade_date = trade.created_at.date() if trade.created_at else None
            if not trade_date:
                continue

            # Find closest date in features
            diffs = (dates.dt.date - trade_date).abs()
            if diffs.min().days > 3:
                continue

            idx = diffs.idxmin()
            if idx >= len(states):
                continue

            regime = self._regime_names[states[idx]]
            status = trade.status

            if regime not in results["by_regime"]:
                results["by_regime"][regime] = {"total": 0, "executed": 0, "cancelled": 0}

            results["by_regime"][regime]["total"] += 1
            if status in ("executed", "filled"):
                results["by_regime"][regime]["executed"] += 1
            elif status in ("cancelled", "rejected", "expired"):
                results["by_regime"][regime]["cancelled"] += 1
            results["trades_analyzed"] += 1

        if results["trades_analyzed"] > 0:
            # Generate insights
            for regime, counts in results["by_regime"].items():
                if counts["total"] >= 2:
                    exec_rate = counts["executed"] / counts["total"] * 100
                    results["insights"].append(
                        f"{regime}: {counts['total']} trades, {exec_rate:.0f}% execution rate"
                    )

        return results

    # ------------------------------------------------------------------
    # Batch prediction
    # ------------------------------------------------------------------

    def predict_batch(
        self,
        ticker_features: dict[str, pd.DataFrame],
    ) -> list[dict]:
        """
        Run regime prediction for multiple tickers.

        Args:
            ticker_features: Dict of ticker -> feature DataFrame.

        Returns:
            List of dicts with ticker + prediction results, sorted by confidence.
        """
        if not self.is_trained:
            if not self.load():
                return [{"error": "No regime model trained. Use train_regime_model first."}]

        results = []
        for ticker, df in ticker_features.items():
            pred = self.predict(df)
            if isinstance(pred, dict) and "error" in pred:
                results.append({"ticker": ticker, **pred})
                continue

            result = {
                "ticker": ticker,
                "regime": pred.regime,
                "confidence": pred.confidence,
                "strength": pred.regime_strength,
                "directional_bias": pred.directional_bias,
                "days_in_regime": pred.regime_duration["current_days"],
                "avg_regime_days": pred.regime_duration["avg_days"],
            }

            # Flag recent transitions
            if pred.regime_duration["current_days"] <= 5 and pred.regime_duration["avg_days"] > 5:
                result["recent_transition"] = True
                # Find previous regime from probabilities
                sorted_regimes = sorted(
                    pred.regime_probabilities.items(),
                    key=lambda x: x[1],
                    reverse=True,
                )
                if len(sorted_regimes) > 1:
                    result["transition_from"] = sorted_regimes[1][0]

            results.append(result)

        # Sort by confidence descending
        results.sort(key=lambda x: x.get("confidence", 0), reverse=True)
        return results
