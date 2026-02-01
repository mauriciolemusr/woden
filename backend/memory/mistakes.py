"""
Woden Trading Assistant - Mistake Tracking

Tracks trading mistakes and rule violations to help the system learn.
Mistakes are categorized, tracked, and used for persona evolution.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class MistakeCategory(str, Enum):
    """Categories of trading mistakes."""
    # Entry mistakes
    ENTRY_TOO_EARLY = "entry_too_early"
    ENTRY_TOO_LATE = "entry_too_late"
    ENTRY_BAD_TIMING = "entry_bad_timing"
    ENTRY_AGAINST_TREND = "entry_against_trend"
    ENTRY_NO_CONFIRMATION = "entry_no_confirmation"

    # Exit mistakes
    EXIT_TOO_EARLY = "exit_too_early"
    EXIT_TOO_LATE = "exit_too_late"
    EXIT_STOP_HIT = "exit_stop_hit"
    EXIT_PANIC = "exit_panic"
    EXIT_NO_PLAN = "exit_no_plan"

    # Position sizing
    SIZE_TOO_LARGE = "size_too_large"
    SIZE_TOO_SMALL = "size_too_small"
    SIZE_UNBALANCED = "size_unbalanced"

    # Risk management
    RISK_NO_STOP = "risk_no_stop"
    RISK_STOP_TOO_TIGHT = "risk_stop_too_tight"
    RISK_STOP_TOO_WIDE = "risk_stop_too_wide"
    RISK_EXCESSIVE_EXPOSURE = "risk_excessive_exposure"

    # Behavioral
    BEHAVIORAL_FOMO = "behavioral_fomo"
    BEHAVIORAL_REVENGE = "behavioral_revenge"
    BEHAVIORAL_OVERTRADING = "behavioral_overtrading"
    BEHAVIORAL_HESITATION = "behavioral_hesitation"
    BEHAVIORAL_GREED = "behavioral_greed"
    BEHAVIORAL_FEAR = "behavioral_fear"

    # Rule violations
    RULE_VIOLATION = "rule_violation"

    # Analysis mistakes
    ANALYSIS_WRONG_THESIS = "analysis_wrong_thesis"
    ANALYSIS_MISSED_RISK = "analysis_missed_risk"
    ANALYSIS_OVERCONFIDENT = "analysis_overconfident"

    # Other
    OTHER = "other"


class MistakeSeverity(str, Enum):
    """Severity of a mistake."""
    MINOR = "minor"  # Learning opportunity
    MODERATE = "moderate"  # Should be addressed
    MAJOR = "major"  # Significant impact
    CRITICAL = "critical"  # Rule violation or major loss


@dataclass
class Mistake:
    """Represents a trading mistake."""
    id: str
    category: MistakeCategory
    severity: MistakeSeverity

    # Description
    title: str
    description: str
    lesson_learned: str

    # Context
    trade_id: str | None = None
    symbol: str | None = None
    strategy: str | None = None

    # Impact
    pnl_impact: Decimal | None = None
    rule_violated: str | None = None

    # Timestamps
    occurred_at: datetime | None = None
    recorded_at: datetime | None = None

    # Tracking
    times_repeated: int = 1
    addressed: bool = False
    addressed_at: datetime | None = None
    resolution: str | None = None

    # Tags for filtering
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "category": self.category.value,
            "severity": self.severity.value,
            "title": self.title,
            "description": self.description,
            "lesson_learned": self.lesson_learned,
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "strategy": self.strategy,
            "pnl_impact": str(self.pnl_impact) if self.pnl_impact else None,
            "rule_violated": self.rule_violated,
            "occurred_at": self.occurred_at.isoformat() if self.occurred_at else None,
            "recorded_at": self.recorded_at.isoformat() if self.recorded_at else None,
            "times_repeated": self.times_repeated,
            "addressed": self.addressed,
            "addressed_at": self.addressed_at.isoformat() if self.addressed_at else None,
            "resolution": self.resolution,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Mistake:
        """Create Mistake from dictionary."""
        return cls(
            id=data["id"],
            category=MistakeCategory(data["category"]),
            severity=MistakeSeverity(data["severity"]),
            title=data["title"],
            description=data["description"],
            lesson_learned=data.get("lesson_learned", ""),
            trade_id=data.get("trade_id"),
            symbol=data.get("symbol"),
            strategy=data.get("strategy"),
            pnl_impact=Decimal(data["pnl_impact"]) if data.get("pnl_impact") else None,
            rule_violated=data.get("rule_violated"),
            occurred_at=datetime.fromisoformat(data["occurred_at"]) if data.get("occurred_at") else None,
            recorded_at=datetime.fromisoformat(data["recorded_at"]) if data.get("recorded_at") else None,
            times_repeated=data.get("times_repeated", 1),
            addressed=data.get("addressed", False),
            addressed_at=datetime.fromisoformat(data["addressed_at"]) if data.get("addressed_at") else None,
            resolution=data.get("resolution"),
            tags=data.get("tags", []),
        )


class MistakeTracker:
    """
    Tracks trading mistakes and rule violations.

    Mistakes are stored in append-only JSONL files and also
    aggregated for quick lookups and statistics.
    """

    def __init__(self, mistakes_dir: Path):
        """
        Initialize the mistake tracker.

        Args:
            mistakes_dir: Directory to store mistake files
        """
        self._mistakes_dir = mistakes_dir
        self._lock = asyncio.Lock()
        self._initialized = False

        # Cache of recent/active mistakes
        self._active_mistakes: dict[str, Mistake] = {}

    async def initialize(self) -> None:
        """Initialize the mistake tracker and load active mistakes."""
        self._mistakes_dir.mkdir(parents=True, exist_ok=True)

        # Load active (unaddressed) mistakes
        await self._load_active_mistakes()
        self._initialized = True

        logger.info(
            f"Mistake tracker initialized. {len(self._active_mistakes)} active mistakes."
        )

    async def _load_active_mistakes(self) -> None:
        """Load active (unaddressed) mistakes from the summary file."""
        active_file = self._mistakes_dir / "active_mistakes.json"

        if not active_file.exists():
            return

        try:
            with open(active_file) as f:
                data = json.load(f)
                for mistake_data in data.get("mistakes", []):
                    mistake = Mistake.from_dict(mistake_data)
                    self._active_mistakes[mistake.id] = mistake
        except Exception as e:
            logger.error(f"Failed to load active mistakes: {e}")

    async def _save_active_mistakes(self) -> None:
        """Save active mistakes to the summary file."""
        active_file = self._mistakes_dir / "active_mistakes.json"

        data = {
            "last_updated": datetime.utcnow().isoformat(),
            "mistakes": [m.to_dict() for m in self._active_mistakes.values()]
        }

        with open(active_file, "w") as f:
            json.dump(data, f, indent=2, default=str)

    def _get_log_file(self, dt: datetime | None = None) -> Path:
        """Get the mistake log file for a given date."""
        if dt is None:
            dt = datetime.utcnow()
        return self._mistakes_dir / f"mistakes_{dt.strftime('%Y-%m')}.jsonl"

    async def record_mistake(
        self,
        category: MistakeCategory,
        severity: MistakeSeverity,
        title: str,
        description: str,
        lesson_learned: str,
        trade_id: str | None = None,
        symbol: str | None = None,
        strategy: str | None = None,
        pnl_impact: Decimal | None = None,
        rule_violated: str | None = None,
        tags: list[str] | None = None,
    ) -> Mistake:
        """
        Record a new mistake.

        Args:
            category: Category of mistake
            severity: Severity level
            title: Short title
            description: Detailed description
            lesson_learned: What should be learned from this
            trade_id: Related trade ID
            symbol: Related symbol
            strategy: Related strategy
            pnl_impact: P&L impact of the mistake
            rule_violated: Rule that was violated, if any
            tags: Tags for filtering

        Returns:
            The recorded mistake
        """
        if not self._initialized:
            raise RuntimeError("Mistake tracker not initialized")

        mistake_id = f"mst_{datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')}"

        mistake = Mistake(
            id=mistake_id,
            category=category,
            severity=severity,
            title=title,
            description=description,
            lesson_learned=lesson_learned,
            trade_id=trade_id,
            symbol=symbol,
            strategy=strategy,
            pnl_impact=pnl_impact,
            rule_violated=rule_violated,
            occurred_at=datetime.utcnow(),
            recorded_at=datetime.utcnow(),
            tags=tags or [],
        )

        async with self._lock:
            # Check for similar recent mistakes (potential repeats)
            similar = await self._find_similar_mistake(mistake)
            if similar:
                similar.times_repeated += 1
                if severity.value > similar.severity.value:
                    similar.severity = severity
                await self._save_active_mistakes()
                logger.info(f"Mistake repeated: {similar.id} (count: {similar.times_repeated})")
                return similar

            # Append to log file
            log_file = self._get_log_file()
            with open(log_file, "a") as f:
                f.write(json.dumps(mistake.to_dict(), default=str) + "\n")

            # Add to active mistakes
            self._active_mistakes[mistake_id] = mistake
            await self._save_active_mistakes()

        logger.info(f"Recorded mistake: {mistake_id} - {category.value} - {title}")
        return mistake

    async def _find_similar_mistake(self, new_mistake: Mistake) -> Mistake | None:
        """
        Find a similar active mistake that might be a repeat.

        A mistake is considered similar if:
        - Same category
        - Same symbol (if applicable)
        - Same strategy (if applicable)
        - Occurred in the last 7 days
        """
        from datetime import timedelta

        cutoff = datetime.utcnow() - timedelta(days=7)

        for mistake in self._active_mistakes.values():
            if mistake.addressed:
                continue
            if mistake.category != new_mistake.category:
                continue
            if mistake.occurred_at and mistake.occurred_at < cutoff:
                continue
            if new_mistake.symbol and mistake.symbol and mistake.symbol != new_mistake.symbol:
                continue
            if new_mistake.strategy and mistake.strategy and mistake.strategy != new_mistake.strategy:
                continue
            return mistake

        return None

    async def mark_addressed(
        self,
        mistake_id: str,
        resolution: str,
    ) -> bool:
        """
        Mark a mistake as addressed.

        Args:
            mistake_id: ID of mistake to mark
            resolution: How the mistake was addressed

        Returns:
            True if mistake was found and marked
        """
        async with self._lock:
            if mistake_id not in self._active_mistakes:
                return False

            mistake = self._active_mistakes[mistake_id]
            mistake.addressed = True
            mistake.addressed_at = datetime.utcnow()
            mistake.resolution = resolution

            # Move from active to addressed
            del self._active_mistakes[mistake_id]
            await self._save_active_mistakes()

            # Log the resolution
            log_file = self._mistakes_dir / "addressed.jsonl"
            with open(log_file, "a") as f:
                f.write(json.dumps(mistake.to_dict(), default=str) + "\n")

        logger.info(f"Mistake addressed: {mistake_id}")
        return True

    async def get_active_mistakes(
        self,
        category: MistakeCategory | None = None,
        severity: MistakeSeverity | None = None,
    ) -> list[Mistake]:
        """
        Get all active (unaddressed) mistakes.

        Args:
            category: Filter by category
            severity: Filter by severity

        Returns:
            List of active mistakes
        """
        mistakes = list(self._active_mistakes.values())

        if category:
            mistakes = [m for m in mistakes if m.category == category]
        if severity:
            mistakes = [m for m in mistakes if m.severity == severity]

        return sorted(
            mistakes,
            key=lambda m: (
                -["minor", "moderate", "major", "critical"].index(m.severity.value),
                -(m.occurred_at.timestamp() if m.occurred_at else 0)
            )
        )

    async def get_repeated_mistakes(self, min_count: int = 2) -> list[Mistake]:
        """Get mistakes that have been repeated multiple times."""
        return [
            m for m in self._active_mistakes.values()
            if m.times_repeated >= min_count
        ]

    async def get_mistakes_by_category(self) -> dict[MistakeCategory, list[Mistake]]:
        """Group all active mistakes by category."""
        by_category: dict[MistakeCategory, list[Mistake]] = {}
        for mistake in self._active_mistakes.values():
            if mistake.category not in by_category:
                by_category[mistake.category] = []
            by_category[mistake.category].append(mistake)
        return by_category

    async def get_statistics(self) -> dict:
        """
        Get mistake statistics.

        Returns:
            Dictionary of statistics
        """
        all_mistakes: list[Mistake] = []

        # Load all mistakes from log files
        for file_path in self._mistakes_dir.glob("mistakes_*.jsonl"):
            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    all_mistakes.append(Mistake.from_dict(data))

        if not all_mistakes:
            return {
                "total_mistakes": 0,
                "active_count": 0,
                "addressed_count": 0,
                "by_category": {},
                "by_severity": {},
                "total_pnl_impact": "0",
                "most_repeated": None,
            }

        by_category: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        total_pnl_impact = Decimal("0")
        most_repeated = None
        max_repeats = 0

        for mistake in all_mistakes:
            cat = mistake.category.value
            sev = mistake.severity.value

            by_category[cat] = by_category.get(cat, 0) + 1
            by_severity[sev] = by_severity.get(sev, 0) + 1

            if mistake.pnl_impact:
                total_pnl_impact += mistake.pnl_impact

            if mistake.times_repeated > max_repeats:
                max_repeats = mistake.times_repeated
                most_repeated = mistake.to_dict()

        addressed_count = sum(1 for m in all_mistakes if m.addressed)

        return {
            "total_mistakes": len(all_mistakes),
            "active_count": len(self._active_mistakes),
            "addressed_count": addressed_count,
            "by_category": by_category,
            "by_severity": by_severity,
            "total_pnl_impact": str(total_pnl_impact),
            "most_repeated": most_repeated,
        }

    async def get_recent_mistakes(
        self,
        limit: int = 20,
        include_addressed: bool = False,
    ) -> list[Mistake]:
        """
        Get recent mistakes.

        Args:
            limit: Maximum number to return
            include_addressed: Include addressed mistakes

        Returns:
            List of recent mistakes
        """
        mistakes: list[Mistake] = []

        # Get from active first
        mistakes.extend(self._active_mistakes.values())

        if include_addressed:
            addressed_file = self._mistakes_dir / "addressed.jsonl"
            if addressed_file.exists():
                with open(addressed_file) as f:
                    for line in f:
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        mistakes.append(Mistake.from_dict(data))

        # Sort by occurred_at descending
        mistakes.sort(
            key=lambda m: m.occurred_at.timestamp() if m.occurred_at else 0,
            reverse=True
        )

        return mistakes[:limit]

    async def analyze_trade_for_mistakes(
        self,
        trade_id: str,
        entry_price: Decimal,
        exit_price: Decimal | None,
        stop_loss_price: Decimal | None,
        take_profit_price: Decimal | None,
        pnl: Decimal | None,
        pnl_percent: float | None,
        symbol: str,
        strategy: str,
        confidence: float,
        held_hours: float | None,
        exit_reason: str | None,
    ) -> list[Mistake]:
        """
        Analyze a completed trade for potential mistakes.

        This is a heuristic-based analysis. The system will learn
        from these over time.

        Args:
            trade_id: ID of the trade
            entry_price: Entry price
            exit_price: Exit price
            stop_loss_price: Stop loss price
            take_profit_price: Take profit price
            pnl: Realized P&L
            pnl_percent: P&L percentage
            symbol: Symbol traded
            strategy: Strategy used
            confidence: Confidence at entry
            held_hours: Hours position was held
            exit_reason: Why the trade was exited

        Returns:
            List of detected mistakes
        """
        detected: list[Mistake] = []

        # Check for no stop loss
        if not stop_loss_price:
            mistake = await self.record_mistake(
                category=MistakeCategory.RISK_NO_STOP,
                severity=MistakeSeverity.MAJOR,
                title="No Stop Loss Set",
                description=f"Trade {trade_id} ({symbol}) had no stop loss defined",
                lesson_learned="Always set a stop loss before entering a trade",
                trade_id=trade_id,
                symbol=symbol,
                strategy=strategy,
                pnl_impact=pnl if pnl and pnl < 0 else None,
            )
            detected.append(mistake)

        # Check if stop was hit with large loss
        if exit_reason and "stop" in exit_reason.lower() and pnl_percent and pnl_percent < -5:
            mistake = await self.record_mistake(
                category=MistakeCategory.RISK_STOP_TOO_WIDE,
                severity=MistakeSeverity.MODERATE,
                title="Stop Loss Too Wide",
                description=f"Trade {trade_id} hit stop loss with {pnl_percent:.1f}% loss",
                lesson_learned="Consider tighter stop losses or smaller position sizes",
                trade_id=trade_id,
                symbol=symbol,
                strategy=strategy,
                pnl_impact=pnl,
            )
            detected.append(mistake)

        # Check for exiting too early (before take profit when it later hit)
        if take_profit_price and exit_price:
            # If we exited below take profit but were profitable
            if pnl and pnl > 0:
                distance_to_tp = float(abs(take_profit_price - exit_price))
                distance_from_entry = float(abs(exit_price - entry_price))

                if distance_from_entry > 0 and distance_to_tp > distance_from_entry * 0.5:
                    mistake = await self.record_mistake(
                        category=MistakeCategory.EXIT_TOO_EARLY,
                        severity=MistakeSeverity.MINOR,
                        title="Premature Exit",
                        description=f"Trade {trade_id} exited well before take profit target",
                        lesson_learned="Let winners run to their targets when thesis is intact",
                        trade_id=trade_id,
                        symbol=symbol,
                        strategy=strategy,
                    )
                    detected.append(mistake)

        # Check for overconfidence
        if confidence > 0.85 and pnl and pnl < 0:
            mistake = await self.record_mistake(
                category=MistakeCategory.ANALYSIS_OVERCONFIDENT,
                severity=MistakeSeverity.MODERATE,
                title="Overconfidence in Entry",
                description=f"Trade {trade_id} had {confidence:.0%} confidence but resulted in loss",
                lesson_learned="High confidence does not guarantee success; maintain position sizing discipline",
                trade_id=trade_id,
                symbol=symbol,
                strategy=strategy,
                pnl_impact=pnl,
            )
            detected.append(mistake)

        # Check for holding too long (swing trading should be days to weeks)
        if held_hours and held_hours > 24 * 30:  # Over a month
            mistake = await self.record_mistake(
                category=MistakeCategory.EXIT_TOO_LATE,
                severity=MistakeSeverity.MINOR,
                title="Position Held Too Long",
                description=f"Trade {trade_id} was held for {held_hours/24:.0f} days",
                lesson_learned="Review position if trade thesis is taking too long to play out",
                trade_id=trade_id,
                symbol=symbol,
                strategy=strategy,
            )
            detected.append(mistake)

        return detected

    async def get_lessons_for_symbol(self, symbol: str) -> list[str]:
        """Get lessons learned from mistakes related to a symbol."""
        lessons = []
        for mistake in self._active_mistakes.values():
            if mistake.symbol == symbol and mistake.lesson_learned:
                lessons.append(mistake.lesson_learned)
        return lessons

    async def get_lessons_for_strategy(self, strategy: str) -> list[str]:
        """Get lessons learned from mistakes related to a strategy."""
        lessons = []
        for mistake in self._active_mistakes.values():
            if mistake.strategy == strategy and mistake.lesson_learned:
                lessons.append(mistake.lesson_learned)
        return lessons
