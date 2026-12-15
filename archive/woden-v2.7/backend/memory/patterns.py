"""
Woden Trading Assistant - Pattern Recognition

Analyzes completed trades to identify patterns and insights.
Runs asynchronously after trade close to avoid blocking.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.memory.journal import TradeJournal, TradeEntry, TradeOutcome

logger = logging.getLogger(__name__)


class PatternType(str, Enum):
    """Types of patterns that can be recognized."""
    # Time-based patterns
    TIME_OF_DAY = "time_of_day"  # Trades at certain times perform better/worse
    DAY_OF_WEEK = "day_of_week"  # Certain days are better/worse
    MARKET_HOURS = "market_hours"  # Open, mid-day, close patterns

    # Symbol patterns
    SYMBOL_PERFORMANCE = "symbol_performance"  # Performance by symbol
    SECTOR_PERFORMANCE = "sector_performance"  # Performance by sector

    # Strategy patterns
    STRATEGY_EFFECTIVENESS = "strategy_effectiveness"  # Strategy win rates
    STRATEGY_TIMING = "strategy_timing"  # When strategies work best

    # Entry/Exit patterns
    ENTRY_QUALITY = "entry_quality"  # Entry timing quality
    EXIT_TIMING = "exit_timing"  # Exit patterns
    STOP_EFFECTIVENESS = "stop_effectiveness"  # Stop loss hit patterns

    # Behavioral patterns
    OVERTRADING = "overtrading"  # Trading too frequently
    HESITATION = "hesitation"  # Missing good entries
    PREMATURE_EXIT = "premature_exit"  # Exiting winners too early
    LOSS_CHASING = "loss_chasing"  # Taking bad trades after losses

    # Market condition patterns
    VOLATILITY_PERFORMANCE = "volatility_performance"  # High vs low vol
    TREND_ALIGNMENT = "trend_alignment"  # Trading with/against trend


class PatternSignificance(str, Enum):
    """Significance level of a pattern."""
    LOW = "low"  # Interesting but not actionable
    MEDIUM = "medium"  # Worth monitoring
    HIGH = "high"  # Should influence trading
    CRITICAL = "critical"  # Must address immediately


@dataclass
class Pattern:
    """Represents a recognized trading pattern."""
    id: str
    type: PatternType
    significance: PatternSignificance

    # Pattern description
    title: str
    description: str
    recommendation: str

    # Statistical backing
    sample_size: int
    confidence: float  # 0.0 to 1.0
    p_value: float | None = None  # Statistical significance

    # Impact metrics
    win_rate_impact: float | None = None  # +/- effect on win rate
    pnl_impact: Decimal | None = None  # +/- effect on PnL

    # Evidence
    supporting_trades: list[str] = field(default_factory=list)  # Trade IDs
    timeframe: str = ""  # e.g., "last 30 days"

    # Metadata
    first_detected: datetime | None = None
    last_updated: datetime | None = None
    times_observed: int = 1
    is_active: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "type": self.type.value,
            "significance": self.significance.value,
            "title": self.title,
            "description": self.description,
            "recommendation": self.recommendation,
            "sample_size": self.sample_size,
            "confidence": self.confidence,
            "p_value": self.p_value,
            "win_rate_impact": self.win_rate_impact,
            "pnl_impact": str(self.pnl_impact) if self.pnl_impact else None,
            "supporting_trades": self.supporting_trades,
            "timeframe": self.timeframe,
            "first_detected": self.first_detected.isoformat() if self.first_detected else None,
            "last_updated": self.last_updated.isoformat() if self.last_updated else None,
            "times_observed": self.times_observed,
            "is_active": self.is_active,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Pattern:
        """Create Pattern from dictionary."""
        return cls(
            id=data["id"],
            type=PatternType(data["type"]),
            significance=PatternSignificance(data["significance"]),
            title=data["title"],
            description=data["description"],
            recommendation=data["recommendation"],
            sample_size=data["sample_size"],
            confidence=data["confidence"],
            p_value=data.get("p_value"),
            win_rate_impact=data.get("win_rate_impact"),
            pnl_impact=Decimal(data["pnl_impact"]) if data.get("pnl_impact") else None,
            supporting_trades=data.get("supporting_trades", []),
            timeframe=data.get("timeframe", ""),
            first_detected=datetime.fromisoformat(data["first_detected"]) if data.get("first_detected") else None,
            last_updated=datetime.fromisoformat(data["last_updated"]) if data.get("last_updated") else None,
            times_observed=data.get("times_observed", 1),
            is_active=data.get("is_active", True),
        )


class PatternRecognizer:
    """
    Recognizes trading patterns from completed trades.

    Runs asynchronously after trade close to avoid blocking.
    Patterns are stored in JSON files for persistence.
    """

    # Minimum trades required for pattern recognition
    MIN_TRADES_FOR_PATTERN = 5

    # Minimum confidence for pattern to be significant
    MIN_CONFIDENCE_THRESHOLD = 0.6

    def __init__(self, patterns_dir: Path):
        """
        Initialize the pattern recognizer.

        Args:
            patterns_dir: Directory to store pattern files
        """
        self._patterns_dir = patterns_dir
        self._patterns: dict[str, Pattern] = {}
        self._lock = asyncio.Lock()
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize the pattern recognizer and load existing patterns."""
        self._patterns_dir.mkdir(parents=True, exist_ok=True)

        # Load existing patterns
        await self._load_patterns()
        self._initialized = True

        logger.info(f"Pattern recognizer initialized. {len(self._patterns)} patterns loaded.")

    async def _load_patterns(self) -> None:
        """Load patterns from disk."""
        patterns_file = self._patterns_dir / "patterns.json"

        if not patterns_file.exists():
            return

        try:
            with open(patterns_file) as f:
                data = json.load(f)
                for pattern_data in data.get("patterns", []):
                    pattern = Pattern.from_dict(pattern_data)
                    self._patterns[pattern.id] = pattern
        except Exception as e:
            logger.error(f"Failed to load patterns: {e}")

    async def _save_patterns(self) -> None:
        """Save patterns to disk."""
        patterns_file = self._patterns_dir / "patterns.json"

        data = {
            "last_updated": datetime.utcnow().isoformat(),
            "patterns": [p.to_dict() for p in self._patterns.values()]
        }

        with open(patterns_file, "w") as f:
            json.dump(data, f, indent=2, default=str)

    async def analyze_trade(self, trade_id: str, journal: TradeJournal) -> list[Pattern]:
        """
        Analyze a completed trade for patterns.

        This is called asynchronously after a trade closes.

        Args:
            trade_id: ID of the trade to analyze
            journal: Trade journal for context

        Returns:
            List of newly detected or updated patterns
        """
        if not self._initialized:
            raise RuntimeError("Pattern recognizer not initialized")

        from backend.memory.journal import TradeEntry, TradeOutcome

        # Get the trade
        trade = await journal.get_entry(trade_id)
        if not trade:
            logger.warning(f"Trade {trade_id} not found for pattern analysis")
            return []

        # Skip if trade is still open
        if trade.outcome == TradeOutcome.PENDING:
            logger.debug(f"Skipping pattern analysis for open trade {trade_id}")
            return []

        # Get recent trades for context
        recent_trades = await journal.get_entries(limit=100)
        closed_trades = [t for t in recent_trades if t.outcome != TradeOutcome.PENDING]

        if len(closed_trades) < self.MIN_TRADES_FOR_PATTERN:
            logger.debug(f"Not enough trades ({len(closed_trades)}) for pattern analysis")
            return []

        detected_patterns: list[Pattern] = []

        async with self._lock:
            # Run various pattern detectors
            detectors = [
                self._detect_time_patterns,
                self._detect_strategy_patterns,
                self._detect_symbol_patterns,
                self._detect_behavioral_patterns,
            ]

            for detector in detectors:
                try:
                    patterns = await detector(trade, closed_trades)
                    detected_patterns.extend(patterns)
                except Exception as e:
                    logger.error(f"Pattern detector failed: {e}")

            # Save updated patterns
            if detected_patterns:
                await self._save_patterns()

        logger.info(f"Pattern analysis complete for {trade_id}. {len(detected_patterns)} patterns detected/updated.")
        return detected_patterns

    async def _detect_time_patterns(
        self, trade: TradeEntry, trades: list[TradeEntry]
    ) -> list[Pattern]:
        """Detect time-based trading patterns."""
        from backend.memory.journal import TradeOutcome

        patterns: list[Pattern] = []

        if not trade.entered_at:
            return patterns

        # Analyze by hour of day
        hour_trades: dict[int, list[TradeEntry]] = {}
        for t in trades:
            if t.entered_at:
                hour = t.entered_at.hour
                if hour not in hour_trades:
                    hour_trades[hour] = []
                hour_trades[hour].append(t)

        # Check if certain hours are significantly better/worse
        trade_hour = trade.entered_at.hour
        if trade_hour in hour_trades and len(hour_trades[trade_hour]) >= self.MIN_TRADES_FOR_PATTERN:
            hour_entries = hour_trades[trade_hour]
            hour_wins = [t for t in hour_entries if t.outcome == TradeOutcome.WIN]
            hour_win_rate = len(hour_wins) / len(hour_entries)

            overall_wins = [t for t in trades if t.outcome == TradeOutcome.WIN]
            overall_win_rate = len(overall_wins) / len(trades) if trades else 0

            # If this hour significantly differs from average
            if abs(hour_win_rate - overall_win_rate) > 0.15:
                pattern_id = f"time_hour_{trade_hour}"

                if hour_win_rate > overall_win_rate:
                    description = f"Trades entered between {trade_hour}:00-{trade_hour+1}:00 have a {hour_win_rate:.0%} win rate, significantly above average ({overall_win_rate:.0%})"
                    recommendation = f"Consider prioritizing trade entries during the {trade_hour}:00 hour"
                    significance = PatternSignificance.MEDIUM
                else:
                    description = f"Trades entered between {trade_hour}:00-{trade_hour+1}:00 have only a {hour_win_rate:.0%} win rate, below average ({overall_win_rate:.0%})"
                    recommendation = f"Be more cautious with trades during the {trade_hour}:00 hour"
                    significance = PatternSignificance.HIGH if hour_win_rate < 0.4 else PatternSignificance.MEDIUM

                pattern = Pattern(
                    id=pattern_id,
                    type=PatternType.TIME_OF_DAY,
                    significance=significance,
                    title=f"Time-of-Day Pattern ({trade_hour}:00)",
                    description=description,
                    recommendation=recommendation,
                    sample_size=len(hour_entries),
                    confidence=min(0.95, 0.5 + (len(hour_entries) / 20)),
                    win_rate_impact=hour_win_rate - overall_win_rate,
                    supporting_trades=[t.id for t in hour_entries[-10:]],
                    timeframe="last 100 trades",
                    first_detected=datetime.utcnow(),
                    last_updated=datetime.utcnow(),
                )

                # Update or add pattern
                if pattern_id in self._patterns:
                    existing = self._patterns[pattern_id]
                    pattern.first_detected = existing.first_detected
                    pattern.times_observed = existing.times_observed + 1
                self._patterns[pattern_id] = pattern
                patterns.append(pattern)

        # Analyze by day of week
        dow_trades: dict[int, list[TradeEntry]] = {}
        for t in trades:
            if t.entered_at:
                dow = t.entered_at.weekday()
                if dow not in dow_trades:
                    dow_trades[dow] = []
                dow_trades[dow].append(t)

        days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        trade_dow = trade.entered_at.weekday()

        if trade_dow in dow_trades and len(dow_trades[trade_dow]) >= self.MIN_TRADES_FOR_PATTERN:
            dow_entries = dow_trades[trade_dow]
            dow_wins = [t for t in dow_entries if t.outcome == TradeOutcome.WIN]
            dow_win_rate = len(dow_wins) / len(dow_entries)

            overall_win_rate = len(overall_wins) / len(trades) if trades else 0

            if abs(dow_win_rate - overall_win_rate) > 0.15:
                pattern_id = f"time_dow_{trade_dow}"
                day_name = days[trade_dow]

                if dow_win_rate > overall_win_rate:
                    description = f"Trades on {day_name}s have a {dow_win_rate:.0%} win rate, above average ({overall_win_rate:.0%})"
                    recommendation = f"{day_name}s appear to be good trading days"
                    significance = PatternSignificance.MEDIUM
                else:
                    description = f"Trades on {day_name}s have only a {dow_win_rate:.0%} win rate, below average ({overall_win_rate:.0%})"
                    recommendation = f"Consider reducing trading activity on {day_name}s"
                    significance = PatternSignificance.HIGH if dow_win_rate < 0.4 else PatternSignificance.MEDIUM

                pattern = Pattern(
                    id=pattern_id,
                    type=PatternType.DAY_OF_WEEK,
                    significance=significance,
                    title=f"Day-of-Week Pattern ({day_name})",
                    description=description,
                    recommendation=recommendation,
                    sample_size=len(dow_entries),
                    confidence=min(0.95, 0.5 + (len(dow_entries) / 20)),
                    win_rate_impact=dow_win_rate - overall_win_rate,
                    supporting_trades=[t.id for t in dow_entries[-10:]],
                    timeframe="last 100 trades",
                    first_detected=datetime.utcnow(),
                    last_updated=datetime.utcnow(),
                )

                if pattern_id in self._patterns:
                    existing = self._patterns[pattern_id]
                    pattern.first_detected = existing.first_detected
                    pattern.times_observed = existing.times_observed + 1
                self._patterns[pattern_id] = pattern
                patterns.append(pattern)

        return patterns

    async def _detect_strategy_patterns(
        self, trade: TradeEntry, trades: list[TradeEntry]
    ) -> list[Pattern]:
        """Detect strategy-based patterns."""
        from backend.memory.journal import TradeOutcome

        patterns: list[Pattern] = []

        if not trade.strategy:
            return patterns

        # Group trades by strategy
        strategy_trades: dict[str, list[TradeEntry]] = {}
        for t in trades:
            if t.strategy:
                if t.strategy not in strategy_trades:
                    strategy_trades[t.strategy] = []
                strategy_trades[t.strategy].append(t)

        if trade.strategy not in strategy_trades:
            return patterns

        strategy_entries = strategy_trades[trade.strategy]
        if len(strategy_entries) < self.MIN_TRADES_FOR_PATTERN:
            return patterns

        strategy_wins = [t for t in strategy_entries if t.outcome == TradeOutcome.WIN]
        strategy_win_rate = len(strategy_wins) / len(strategy_entries)

        overall_wins = [t for t in trades if t.outcome == TradeOutcome.WIN]
        overall_win_rate = len(overall_wins) / len(trades) if trades else 0

        # Calculate PnL
        strategy_pnl = sum(
            (t.realized_pnl or Decimal("0")) for t in strategy_entries
        )
        avg_pnl = strategy_pnl / len(strategy_entries)

        pattern_id = f"strategy_{trade.strategy.lower().replace(' ', '_')}"

        if strategy_win_rate > overall_win_rate + 0.1:
            significance = PatternSignificance.MEDIUM
            description = f"Strategy '{trade.strategy}' has a {strategy_win_rate:.0%} win rate, above average ({overall_win_rate:.0%}). Average P&L: ${avg_pnl:.2f}"
            recommendation = f"Consider increasing allocation to '{trade.strategy}' strategy"
        elif strategy_win_rate < overall_win_rate - 0.1:
            significance = PatternSignificance.HIGH
            description = f"Strategy '{trade.strategy}' has only a {strategy_win_rate:.0%} win rate, below average ({overall_win_rate:.0%}). Average P&L: ${avg_pnl:.2f}"
            recommendation = f"Review '{trade.strategy}' strategy - consider reducing allocation or refining entry criteria"
        else:
            significance = PatternSignificance.LOW
            description = f"Strategy '{trade.strategy}' has a {strategy_win_rate:.0%} win rate, in line with average ({overall_win_rate:.0%})"
            recommendation = "Strategy performing as expected"

        pattern = Pattern(
            id=pattern_id,
            type=PatternType.STRATEGY_EFFECTIVENESS,
            significance=significance,
            title=f"Strategy Performance: {trade.strategy}",
            description=description,
            recommendation=recommendation,
            sample_size=len(strategy_entries),
            confidence=min(0.95, 0.5 + (len(strategy_entries) / 20)),
            win_rate_impact=strategy_win_rate - overall_win_rate,
            pnl_impact=avg_pnl,
            supporting_trades=[t.id for t in strategy_entries[-10:]],
            timeframe="last 100 trades",
            first_detected=datetime.utcnow(),
            last_updated=datetime.utcnow(),
        )

        if pattern_id in self._patterns:
            existing = self._patterns[pattern_id]
            pattern.first_detected = existing.first_detected
            pattern.times_observed = existing.times_observed + 1
        self._patterns[pattern_id] = pattern
        patterns.append(pattern)

        return patterns

    async def _detect_symbol_patterns(
        self, trade: TradeEntry, trades: list[TradeEntry]
    ) -> list[Pattern]:
        """Detect symbol-based patterns."""
        from backend.memory.journal import TradeOutcome

        patterns: list[Pattern] = []

        if not trade.symbol:
            return patterns

        # Group trades by symbol
        symbol_trades = [t for t in trades if t.symbol == trade.symbol]

        if len(symbol_trades) < self.MIN_TRADES_FOR_PATTERN:
            return patterns

        symbol_wins = [t for t in symbol_trades if t.outcome == TradeOutcome.WIN]
        symbol_win_rate = len(symbol_wins) / len(symbol_trades)

        overall_wins = [t for t in trades if t.outcome == TradeOutcome.WIN]
        overall_win_rate = len(overall_wins) / len(trades) if trades else 0

        symbol_pnl = sum(
            (t.realized_pnl or Decimal("0")) for t in symbol_trades
        )

        # Only create pattern if significantly different
        if abs(symbol_win_rate - overall_win_rate) < 0.15:
            return patterns

        pattern_id = f"symbol_{trade.symbol}"

        if symbol_win_rate > overall_win_rate:
            significance = PatternSignificance.MEDIUM
            description = f"{trade.symbol} trades have a {symbol_win_rate:.0%} win rate (overall: {overall_win_rate:.0%}). Total P&L: ${symbol_pnl:.2f}"
            recommendation = f"{trade.symbol} appears to be a good fit for your trading style"
        else:
            significance = PatternSignificance.HIGH if symbol_win_rate < 0.4 else PatternSignificance.MEDIUM
            description = f"{trade.symbol} trades have only a {symbol_win_rate:.0%} win rate (overall: {overall_win_rate:.0%}). Total P&L: ${symbol_pnl:.2f}"
            recommendation = f"Consider avoiding {trade.symbol} or refining your approach to this symbol"

        pattern = Pattern(
            id=pattern_id,
            type=PatternType.SYMBOL_PERFORMANCE,
            significance=significance,
            title=f"Symbol Performance: {trade.symbol}",
            description=description,
            recommendation=recommendation,
            sample_size=len(symbol_trades),
            confidence=min(0.95, 0.5 + (len(symbol_trades) / 20)),
            win_rate_impact=symbol_win_rate - overall_win_rate,
            pnl_impact=symbol_pnl,
            supporting_trades=[t.id for t in symbol_trades[-10:]],
            timeframe="last 100 trades",
            first_detected=datetime.utcnow(),
            last_updated=datetime.utcnow(),
        )

        if pattern_id in self._patterns:
            existing = self._patterns[pattern_id]
            pattern.first_detected = existing.first_detected
            pattern.times_observed = existing.times_observed + 1
        self._patterns[pattern_id] = pattern
        patterns.append(pattern)

        return patterns

    async def _detect_behavioral_patterns(
        self, trade: TradeEntry, trades: list[TradeEntry]
    ) -> list[Pattern]:
        """Detect behavioral patterns like overtrading or premature exits."""
        from backend.memory.journal import TradeOutcome

        patterns: list[Pattern] = []

        # Detect overtrading (too many trades in a short period after losses)
        recent_window = timedelta(hours=4)
        if trade.entered_at:
            trades_in_window = [
                t for t in trades
                if t.entered_at and
                trade.entered_at - recent_window <= t.entered_at <= trade.entered_at
            ]

            if len(trades_in_window) >= 5:  # 5+ trades in 4 hours
                # Check if previous trades were losses
                losses_before = [
                    t for t in trades_in_window[:-1]
                    if t.outcome == TradeOutcome.LOSS
                ]

                if len(losses_before) >= 2:
                    pattern_id = "behavioral_overtrading"

                    pattern = Pattern(
                        id=pattern_id,
                        type=PatternType.OVERTRADING,
                        significance=PatternSignificance.HIGH,
                        title="Overtrading After Losses",
                        description=f"Detected {len(trades_in_window)} trades in a 4-hour window after {len(losses_before)} losses. This suggests potential revenge trading.",
                        recommendation="Consider implementing a mandatory cool-down period after consecutive losses",
                        sample_size=len(trades_in_window),
                        confidence=0.8,
                        supporting_trades=[t.id for t in trades_in_window],
                        timeframe="last 4 hours",
                        first_detected=datetime.utcnow(),
                        last_updated=datetime.utcnow(),
                    )

                    if pattern_id in self._patterns:
                        existing = self._patterns[pattern_id]
                        pattern.first_detected = existing.first_detected
                        pattern.times_observed = existing.times_observed + 1
                    self._patterns[pattern_id] = pattern
                    patterns.append(pattern)

        # Detect premature exits (exiting winners too early)
        if trade.outcome == TradeOutcome.WIN and trade.take_profit_price:
            if trade.exit_price and trade.take_profit_price:
                # Calculate how close to take profit we exited
                distance_to_tp = abs(trade.take_profit_price - trade.exit_price)
                distance_from_entry = abs(trade.exit_price - trade.entry_price)

                if distance_from_entry > 0:
                    exit_efficiency = 1 - (float(distance_to_tp) / float(distance_from_entry))

                    if exit_efficiency < 0.5:  # Exited before 50% of target
                        early_exits = [
                            t for t in trades
                            if t.outcome == TradeOutcome.WIN and
                            t.take_profit_price and t.exit_price and
                            float(abs(t.take_profit_price - t.exit_price)) / max(float(abs(t.exit_price - t.entry_price)), 0.01) > 0.5
                        ]

                        if len(early_exits) >= self.MIN_TRADES_FOR_PATTERN:
                            pattern_id = "behavioral_premature_exit"

                            pattern = Pattern(
                                id=pattern_id,
                                type=PatternType.PREMATURE_EXIT,
                                significance=PatternSignificance.MEDIUM,
                                title="Premature Exit Pattern",
                                description=f"{len(early_exits)} winning trades were exited before reaching 50% of their take-profit target",
                                recommendation="Consider holding winners longer or using trailing stops to capture more profit",
                                sample_size=len(early_exits),
                                confidence=0.7,
                                supporting_trades=[t.id for t in early_exits[-10:]],
                                timeframe="recent trades",
                                first_detected=datetime.utcnow(),
                                last_updated=datetime.utcnow(),
                            )

                            if pattern_id in self._patterns:
                                existing = self._patterns[pattern_id]
                                pattern.first_detected = existing.first_detected
                                pattern.times_observed = existing.times_observed + 1
                            self._patterns[pattern_id] = pattern
                            patterns.append(pattern)

        return patterns

    async def get_all_patterns(self, active_only: bool = True) -> list[Pattern]:
        """
        Get all detected patterns.

        Args:
            active_only: Only return active patterns

        Returns:
            List of patterns
        """
        patterns = list(self._patterns.values())
        if active_only:
            patterns = [p for p in patterns if p.is_active]
        return sorted(patterns, key=lambda p: p.last_updated or datetime.min, reverse=True)

    async def get_patterns_by_type(self, pattern_type: PatternType) -> list[Pattern]:
        """Get patterns of a specific type."""
        return [p for p in self._patterns.values() if p.type == pattern_type and p.is_active]

    async def get_high_significance_patterns(self) -> list[Pattern]:
        """Get patterns with HIGH or CRITICAL significance."""
        return [
            p for p in self._patterns.values()
            if p.is_active and p.significance in (PatternSignificance.HIGH, PatternSignificance.CRITICAL)
        ]

    async def deactivate_pattern(self, pattern_id: str) -> bool:
        """
        Deactivate a pattern (user dismisses it).

        Args:
            pattern_id: ID of pattern to deactivate

        Returns:
            True if pattern was found and deactivated
        """
        if pattern_id in self._patterns:
            self._patterns[pattern_id].is_active = False
            await self._save_patterns()
            return True
        return False

    async def run_full_analysis(self, journal: TradeJournal) -> list[Pattern]:
        """
        Run full pattern analysis on all trades.

        This is a more comprehensive analysis than the per-trade analysis.

        Args:
            journal: Trade journal to analyze

        Returns:
            List of all detected patterns
        """
        from backend.memory.journal import TradeOutcome

        trades = await journal.get_entries(limit=500)
        closed_trades = [t for t in trades if t.outcome != TradeOutcome.PENDING]

        if len(closed_trades) < self.MIN_TRADES_FOR_PATTERN:
            logger.info(f"Not enough closed trades ({len(closed_trades)}) for full analysis")
            return []

        all_patterns: list[Pattern] = []

        async with self._lock:
            # Analyze from the perspective of each trade
            for trade in closed_trades[-20:]:  # Analyze last 20 trades
                detectors = [
                    self._detect_time_patterns,
                    self._detect_strategy_patterns,
                    self._detect_symbol_patterns,
                    self._detect_behavioral_patterns,
                ]

                for detector in detectors:
                    try:
                        patterns = await detector(trade, closed_trades)
                        all_patterns.extend(patterns)
                    except Exception as e:
                        logger.error(f"Detector failed: {e}")

            await self._save_patterns()

        # Deduplicate by ID
        seen = set()
        unique_patterns = []
        for p in all_patterns:
            if p.id not in seen:
                seen.add(p.id)
                unique_patterns.append(p)

        logger.info(f"Full analysis complete. {len(unique_patterns)} unique patterns detected.")
        return unique_patterns
