"""
Woden Trading Assistant - Confidence Scoring

Implements confidence scoring for trading strategies based on historical performance.
Confidence evolves over time as trades complete and patterns emerge.
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)


@dataclass
class StrategyStats:
    """Statistics for a single trading strategy."""
    strategy_id: str
    confidence: float
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    profit_factor: float = 0.0
    max_drawdown_pct: float = 0.0
    win_rate: float = 0.0
    expectancy: float = 0.0
    last_updated: datetime = field(default_factory=datetime.utcnow)

    def update_stats(
        self,
        pnl: float,
        is_win: bool,
    ) -> None:
        """Update stats with a completed trade."""
        self.total_trades += 1
        if is_win:
            self.wins += 1
            # Running average for wins
            self.avg_win = (
                (self.avg_win * (self.wins - 1) + pnl) / self.wins
            )
        else:
            self.losses += 1
            # Running average for losses (store as positive)
            self.avg_loss = (
                (self.avg_loss * (self.losses - 1) + abs(pnl)) / self.losses
            )

        # Recalculate derived metrics
        self.win_rate = self.wins / self.total_trades if self.total_trades > 0 else 0

        if self.avg_loss > 0:
            self.profit_factor = self.avg_win / self.avg_loss
        else:
            self.profit_factor = float("inf") if self.avg_win > 0 else 0

        # Expectancy = (Win% * Avg Win) - (Loss% * Avg Loss)
        loss_rate = 1 - self.win_rate
        self.expectancy = (self.win_rate * self.avg_win) - (loss_rate * self.avg_loss)

        self.last_updated = datetime.utcnow()


class ConfidenceScorer:
    """
    Manages confidence scores for trading strategies.

    Confidence is calculated based on:
    - Win rate
    - Profit factor
    - Number of trades (higher N = more reliable)
    - Recency of trades
    - Expectancy

    Confidence is bounded by guardrails and can only change by limited amounts.
    """

    def __init__(
        self,
        memory_path: Path,
        min_confidence: float = 0.2,
        max_confidence: float = 0.95,
        max_change_per_cycle: float = 0.1,
        min_trades_for_adjustment: int = 10,
    ):
        """
        Initialize the confidence scorer.

        Args:
            memory_path: Path to .woden-memory/persona/
            min_confidence: Minimum allowed confidence
            max_confidence: Maximum allowed confidence
            max_change_per_cycle: Maximum change per reflection cycle
            min_trades_for_adjustment: Minimum trades before adjusting
        """
        self.memory_path = memory_path
        self.confidence_path = memory_path / "confidence.yaml"
        self.min_confidence = min_confidence
        self.max_confidence = max_confidence
        self.max_change_per_cycle = max_change_per_cycle
        self.min_trades_for_adjustment = min_trades_for_adjustment
        self._stats: dict[str, StrategyStats] = {}

    def load(self) -> None:
        """Load confidence data from file."""
        if not self.confidence_path.exists():
            logger.info("No confidence data found, starting fresh")
            return

        with open(self.confidence_path, "r") as f:
            data = yaml.safe_load(f)

        if not data or "strategies" not in data:
            return

        for strategy_id, stats_data in data["strategies"].items():
            self._stats[strategy_id] = StrategyStats(
                strategy_id=strategy_id,
                confidence=stats_data.get("confidence", 0.5),
                total_trades=stats_data.get("total_trades", 0),
                wins=stats_data.get("wins", 0),
                losses=stats_data.get("losses", 0),
                avg_win=stats_data.get("avg_win", 0.0),
                avg_loss=stats_data.get("avg_loss", 0.0),
                profit_factor=stats_data.get("profit_factor", 0.0),
                max_drawdown_pct=stats_data.get("max_drawdown_pct", 0.0),
                win_rate=stats_data.get("win_rate", 0.0),
                expectancy=stats_data.get("expectancy", 0.0),
                last_updated=datetime.fromisoformat(
                    stats_data.get("last_updated", datetime.utcnow().isoformat())
                ),
            )

        logger.info(f"Loaded confidence data for {len(self._stats)} strategies")

    def save(self) -> None:
        """Save confidence data to file."""
        self.memory_path.mkdir(parents=True, exist_ok=True)

        data = {
            "strategies": {
                strategy_id: {
                    "confidence": stats.confidence,
                    "total_trades": stats.total_trades,
                    "wins": stats.wins,
                    "losses": stats.losses,
                    "avg_win": stats.avg_win,
                    "avg_loss": stats.avg_loss,
                    "profit_factor": stats.profit_factor,
                    "max_drawdown_pct": stats.max_drawdown_pct,
                    "win_rate": stats.win_rate,
                    "expectancy": stats.expectancy,
                    "last_updated": stats.last_updated.isoformat(),
                }
                for strategy_id, stats in self._stats.items()
            }
        }

        with open(self.confidence_path, "w") as f:
            yaml.dump(data, f, default_flow_style=False)

        logger.debug("Saved confidence data")

    def get_confidence(self, strategy_id: str) -> float:
        """Get the current confidence for a strategy."""
        if strategy_id not in self._stats:
            return 0.5  # Default confidence for unknown strategies
        return self._stats[strategy_id].confidence

    def get_stats(self, strategy_id: str) -> Optional[StrategyStats]:
        """Get full stats for a strategy."""
        return self._stats.get(strategy_id)

    def initialize_strategy(
        self, strategy_id: str, initial_confidence: float = 0.5
    ) -> None:
        """Initialize a new strategy with default confidence."""
        if strategy_id not in self._stats:
            self._stats[strategy_id] = StrategyStats(
                strategy_id=strategy_id,
                confidence=max(
                    self.min_confidence,
                    min(self.max_confidence, initial_confidence),
                ),
            )
            self.save()

    def record_trade(
        self,
        strategy_id: str,
        pnl: float,
        is_win: bool,
    ) -> float:
        """
        Record a completed trade and update stats.

        Args:
            strategy_id: The strategy that made this trade
            pnl: Profit/loss amount
            is_win: Whether the trade was profitable

        Returns:
            Updated confidence score
        """
        if strategy_id not in self._stats:
            self.initialize_strategy(strategy_id)

        stats = self._stats[strategy_id]
        stats.update_stats(pnl, is_win)
        self.save()

        return stats.confidence

    def calculate_new_confidence(self, strategy_id: str) -> float:
        """
        Calculate new confidence based on current stats.

        Formula weights:
        - Win rate: 30%
        - Profit factor (capped): 25%
        - Sample size reliability: 25%
        - Expectancy: 20%

        Returns:
            Calculated confidence (before guardrail clamping)
        """
        if strategy_id not in self._stats:
            return 0.5

        stats = self._stats[strategy_id]

        if stats.total_trades == 0:
            return stats.confidence

        # Win rate component (0-1)
        win_rate_score = stats.win_rate

        # Profit factor component (cap at 3.0 for scoring)
        pf = min(stats.profit_factor, 3.0)
        # Normalize: 0.5 PF = 0, 1.5 FP = 0.5, 3.0 PF = 1.0
        if pf < 0.5:
            profit_factor_score = 0.0
        elif pf < 1.5:
            profit_factor_score = (pf - 0.5) / 2.0  # 0 to 0.5
        else:
            profit_factor_score = 0.5 + (pf - 1.5) / 3.0  # 0.5 to 1.0

        # Sample size reliability (asymptotic to 1.0)
        # Uses sigmoid-like function: n / (n + k) where k controls the ramp
        k = 20  # At 20 trades, reliability is 0.5
        sample_reliability = stats.total_trades / (stats.total_trades + k)

        # Expectancy component (normalize to 0-1)
        # Assume a "good" expectancy is $100-500 per trade
        if stats.expectancy < 0:
            expectancy_score = 0.0
        else:
            # Cap at $500 for max score
            expectancy_score = min(stats.expectancy / 500.0, 1.0)

        # Weighted combination
        raw_confidence = (
            0.30 * win_rate_score
            + 0.25 * profit_factor_score
            + 0.25 * sample_reliability
            + 0.20 * expectancy_score
        )

        # Scale to confidence range (0.2 to 0.95)
        range_size = self.max_confidence - self.min_confidence
        scaled_confidence = self.min_confidence + (raw_confidence * range_size)

        return scaled_confidence

    def update_confidence(
        self, strategy_id: str, force: bool = False
    ) -> tuple[float, float]:
        """
        Update confidence for a strategy based on current performance.

        Args:
            strategy_id: Strategy to update
            force: If True, allow update even with few trades

        Returns:
            Tuple of (old_confidence, new_confidence)
        """
        if strategy_id not in self._stats:
            return (0.5, 0.5)

        stats = self._stats[strategy_id]
        old_confidence = stats.confidence

        # Check minimum trades requirement
        if not force and stats.total_trades < self.min_trades_for_adjustment:
            logger.debug(
                f"Strategy {strategy_id} has only {stats.total_trades} trades, "
                f"need {self.min_trades_for_adjustment} for adjustment"
            )
            return (old_confidence, old_confidence)

        # Calculate new confidence
        target_confidence = self.calculate_new_confidence(strategy_id)

        # Apply change limits
        delta = target_confidence - old_confidence
        if abs(delta) > self.max_change_per_cycle:
            delta = math.copysign(self.max_change_per_cycle, delta)

        new_confidence = old_confidence + delta

        # Clamp to bounds
        new_confidence = max(self.min_confidence, min(self.max_confidence, new_confidence))

        # Update and save
        stats.confidence = new_confidence
        self.save()

        if abs(new_confidence - old_confidence) > 0.001:
            logger.info(
                f"Updated {strategy_id} confidence: {old_confidence:.3f} -> {new_confidence:.3f}"
            )

        return (old_confidence, new_confidence)

    def get_all_confidences(self) -> dict[str, float]:
        """Get all strategy confidences."""
        return {s_id: stats.confidence for s_id, stats in self._stats.items()}

    def get_summary(self) -> str:
        """Get a human-readable summary of all strategies."""
        lines = ["Strategy Confidence Summary:", "=" * 40]

        for strategy_id, stats in sorted(
            self._stats.items(), key=lambda x: x[1].confidence, reverse=True
        ):
            lines.append(
                f"{strategy_id}:"
                f"  conf={stats.confidence:.2f}"
                f"  trades={stats.total_trades}"
                f"  W/L={stats.wins}/{stats.losses}"
                f"  WR={stats.win_rate:.1%}"
                f"  PF={stats.profit_factor:.2f}"
            )

        return "\n".join(lines)

    def should_use_strategy(
        self, strategy_id: str, min_confidence: float = 0.5
    ) -> bool:
        """Check if a strategy should be used based on confidence."""
        confidence = self.get_confidence(strategy_id)
        return confidence >= min_confidence

    def rank_strategies(self) -> list[tuple[str, float]]:
        """Rank strategies by confidence, highest first."""
        return sorted(
            [(s_id, stats.confidence) for s_id, stats in self._stats.items()],
            key=lambda x: x[1],
            reverse=True,
        )

    def decay_confidence(self, strategy_id: str, decay_rate: float = 0.01) -> None:
        """
        Apply time-based decay to confidence for unused strategies.

        Args:
            strategy_id: Strategy to decay
            decay_rate: Amount to decay (default 1%)
        """
        if strategy_id not in self._stats:
            return

        stats = self._stats[strategy_id]
        old_confidence = stats.confidence
        new_confidence = max(self.min_confidence, stats.confidence - decay_rate)

        if new_confidence != old_confidence:
            stats.confidence = new_confidence
            self.save()
            logger.debug(
                f"Decayed {strategy_id} confidence: {old_confidence:.3f} -> {new_confidence:.3f}"
            )
