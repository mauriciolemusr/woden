"""
Woden Trading Assistant - Rule Management

Manages the lifecycle of trading rules including creation, modification,
activation, and performance tracking.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import yaml

from backend.persona.traits import TradingRule, RuleType, RuleChange

logger = logging.getLogger(__name__)


@dataclass
class RulePerformance:
    """Tracks performance metrics for a single rule."""
    rule_id: str
    trades_since_active: int = 0
    wins_since_active: int = 0
    losses_since_active: int = 0
    total_pnl_since_active: float = 0.0
    violations: int = 0  # Times rule was broken
    saves: int = 0  # Times rule prevented a bad trade
    created_at: datetime = None
    last_evaluated: datetime = None

    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.utcnow()
        if self.last_evaluated is None:
            self.last_evaluated = datetime.utcnow()

    @property
    def win_rate(self) -> float:
        total = self.wins_since_active + self.losses_since_active
        return self.wins_since_active / total if total > 0 else 0.0

    @property
    def performance_impact(self) -> float:
        """Calculate the rule's impact on performance (-1 to 1 scale)."""
        if self.trades_since_active == 0:
            return 0.0

        # Combine multiple factors
        # 1. PnL impact (normalized to ~-1 to 1)
        avg_pnl = self.total_pnl_since_active / self.trades_since_active
        pnl_score = max(-1.0, min(1.0, avg_pnl / 500.0))

        # 2. Save rate (violations vs saves)
        total_events = self.violations + self.saves
        if total_events > 0:
            save_rate = (self.saves - self.violations) / total_events
        else:
            save_rate = 0.0

        # Combine with weights
        return (0.6 * pnl_score) + (0.4 * save_rate)


class RuleManager:
    """
    Manages trading rules and their performance.

    Responsibilities:
    - Track rule performance
    - Suggest rule modifications based on performance
    - Validate rule changes against limits
    - Generate new rule IDs
    """

    def __init__(
        self,
        memory_path: Path,
        max_rules: int = 20,
        max_changes_per_week: int = 3,
    ):
        """
        Initialize the rule manager.

        Args:
            memory_path: Path to .woden-memory/persona/
            max_rules: Maximum number of rules allowed
            max_changes_per_week: Maximum rule changes per week
        """
        self.memory_path = memory_path
        self.rules_path = memory_path / "rules.yaml"
        self.max_rules = max_rules
        self.max_changes_per_week = max_changes_per_week
        self._performance: dict[str, RulePerformance] = {}
        self._change_history: list[RuleChange] = []

    def load(self) -> None:
        """Load rule performance data from file."""
        if not self.rules_path.exists():
            logger.info("No rules data found, starting fresh")
            return

        with open(self.rules_path, "r") as f:
            data = yaml.safe_load(f)

        if not data:
            return

        # Load performance metrics
        for rule_id, perf_data in data.get("performance", {}).items():
            self._performance[rule_id] = RulePerformance(
                rule_id=rule_id,
                trades_since_active=perf_data.get("trades_since_active", 0),
                wins_since_active=perf_data.get("wins_since_active", 0),
                losses_since_active=perf_data.get("losses_since_active", 0),
                total_pnl_since_active=perf_data.get("total_pnl_since_active", 0.0),
                violations=perf_data.get("violations", 0),
                saves=perf_data.get("saves", 0),
                created_at=datetime.fromisoformat(
                    perf_data.get("created_at", datetime.utcnow().isoformat())
                ),
                last_evaluated=datetime.fromisoformat(
                    perf_data.get("last_evaluated", datetime.utcnow().isoformat())
                ),
            )

        # Load change history
        for change_data in data.get("change_history", []):
            self._change_history.append(
                RuleChange(
                    change_type=change_data["change_type"],
                    rule_id=change_data["rule_id"],
                    old_text=change_data.get("old_text"),
                    new_text=change_data.get("new_text"),
                    reason=change_data.get("reason", ""),
                    timestamp=datetime.fromisoformat(change_data["timestamp"]),
                    approved=change_data.get("approved", False),
                    approved_by=change_data.get("approved_by"),
                )
            )

        logger.info(
            f"Loaded performance data for {len(self._performance)} rules"
        )

    def save(self) -> None:
        """Save rule performance data to file."""
        self.memory_path.mkdir(parents=True, exist_ok=True)

        data = {
            "performance": {
                rule_id: {
                    "trades_since_active": perf.trades_since_active,
                    "wins_since_active": perf.wins_since_active,
                    "losses_since_active": perf.losses_since_active,
                    "total_pnl_since_active": perf.total_pnl_since_active,
                    "violations": perf.violations,
                    "saves": perf.saves,
                    "created_at": perf.created_at.isoformat(),
                    "last_evaluated": perf.last_evaluated.isoformat(),
                }
                for rule_id, perf in self._performance.items()
            },
            "change_history": [
                {
                    "change_type": change.change_type,
                    "rule_id": change.rule_id,
                    "old_text": change.old_text,
                    "new_text": change.new_text,
                    "reason": change.reason,
                    "timestamp": change.timestamp.isoformat(),
                    "approved": change.approved,
                    "approved_by": change.approved_by,
                }
                for change in self._change_history[-100:]  # Keep last 100
            ],
        }

        with open(self.rules_path, "w") as f:
            yaml.dump(data, f, default_flow_style=False)

    def generate_rule_id(self) -> str:
        """Generate a unique rule ID."""
        # Format: rule_XXXX where XXXX is a short UUID segment
        short_id = uuid.uuid4().hex[:8]
        return f"rule_{short_id}"

    def get_performance(self, rule_id: str) -> Optional[RulePerformance]:
        """Get performance metrics for a rule."""
        return self._performance.get(rule_id)

    def initialize_rule_performance(self, rule_id: str) -> None:
        """Initialize performance tracking for a new rule."""
        if rule_id not in self._performance:
            self._performance[rule_id] = RulePerformance(rule_id=rule_id)
            self.save()

    def record_trade_with_rule(
        self,
        rule_id: str,
        pnl: float,
        is_win: bool,
    ) -> None:
        """Record a trade that was influenced by a rule."""
        if rule_id not in self._performance:
            self.initialize_rule_performance(rule_id)

        perf = self._performance[rule_id]
        perf.trades_since_active += 1
        perf.total_pnl_since_active += pnl
        if is_win:
            perf.wins_since_active += 1
        else:
            perf.losses_since_active += 1
        perf.last_evaluated = datetime.utcnow()

        self.save()

    def record_rule_violation(self, rule_id: str) -> None:
        """Record a rule violation (rule was broken)."""
        if rule_id not in self._performance:
            self.initialize_rule_performance(rule_id)

        self._performance[rule_id].violations += 1
        self.save()
        logger.warning(f"Rule violation recorded: {rule_id}")

    def record_rule_save(self, rule_id: str) -> None:
        """Record when a rule saved us from a bad trade."""
        if rule_id not in self._performance:
            self.initialize_rule_performance(rule_id)

        self._performance[rule_id].saves += 1
        self.save()
        logger.info(f"Rule save recorded: {rule_id}")

    def record_change(self, change: RuleChange) -> None:
        """Record a rule change for history."""
        self._change_history.append(change)
        self.save()

    def get_changes_this_week(self) -> list[RuleChange]:
        """Get all rule changes from the past week."""
        one_week_ago = datetime.utcnow() - timedelta(days=7)
        return [c for c in self._change_history if c.timestamp > one_week_ago]

    def can_make_change(self) -> tuple[bool, str]:
        """
        Check if a rule change is allowed based on weekly limits.

        Returns:
            Tuple of (allowed, reason)
        """
        changes_this_week = len(self.get_changes_this_week())
        if changes_this_week >= self.max_changes_per_week:
            return (
                False,
                f"Weekly rule change limit reached ({changes_this_week}/{self.max_changes_per_week})"
            )
        return (True, "")

    def can_add_rule(self, current_rule_count: int) -> tuple[bool, str]:
        """
        Check if a new rule can be added.

        Args:
            current_rule_count: Current number of active rules

        Returns:
            Tuple of (allowed, reason)
        """
        if current_rule_count >= self.max_rules:
            return (False, f"Maximum rule count reached ({self.max_rules})")

        allowed, reason = self.can_make_change()
        if not allowed:
            return (False, reason)

        return (True, "")

    def get_underperforming_rules(
        self,
        rules: list[TradingRule],
        min_trades: int = 10,
        impact_threshold: float = -0.2,
    ) -> list[tuple[TradingRule, RulePerformance]]:
        """
        Identify rules that are negatively impacting performance.

        Args:
            rules: List of active rules to evaluate
            min_trades: Minimum trades before evaluating
            impact_threshold: Impact below this is considered underperforming

        Returns:
            List of (rule, performance) tuples for underperforming rules
        """
        underperforming = []

        for rule in rules:
            if not rule.active:
                continue

            perf = self._performance.get(rule.id)
            if perf is None:
                continue

            if perf.trades_since_active < min_trades:
                continue

            if perf.performance_impact < impact_threshold:
                underperforming.append((rule, perf))

        # Sort by impact (worst first)
        return sorted(underperforming, key=lambda x: x[1].performance_impact)

    def get_top_performing_rules(
        self,
        rules: list[TradingRule],
        min_trades: int = 10,
        limit: int = 5,
    ) -> list[tuple[TradingRule, RulePerformance]]:
        """
        Get the best performing rules.

        Args:
            rules: List of rules to evaluate
            min_trades: Minimum trades before evaluating
            limit: Maximum number of rules to return

        Returns:
            List of (rule, performance) tuples for top rules
        """
        performing = []

        for rule in rules:
            if not rule.active:
                continue

            perf = self._performance.get(rule.id)
            if perf is None:
                continue

            if perf.trades_since_active >= min_trades:
                performing.append((rule, perf))

        # Sort by impact (best first)
        sorted_rules = sorted(
            performing, key=lambda x: x[1].performance_impact, reverse=True
        )
        return sorted_rules[:limit]

    def suggest_rule_from_pattern(
        self,
        pattern_description: str,
        pattern_stats: dict,
    ) -> Optional[dict]:
        """
        Suggest a new rule based on an identified pattern.

        Args:
            pattern_description: Description of the pattern
            pattern_stats: Statistics about the pattern

        Returns:
            Suggested rule dict or None if not warranted
        """
        # Only suggest if pattern has enough evidence
        occurrences = pattern_stats.get("occurrences", 0)
        if occurrences < 5:
            return None

        # Check if pattern has positive impact
        win_rate = pattern_stats.get("win_rate", 0)
        if win_rate < 0.6:  # Only suggest rules for patterns with >60% success
            return None

        # Determine rule type from pattern
        pattern_type = pattern_stats.get("type", "timing")
        rule_type = RuleType(pattern_type) if pattern_type in RuleType.__members__ else RuleType.EXECUTION

        return {
            "id": self.generate_rule_id(),
            "text": pattern_description,
            "type": rule_type,
            "priority": 3,  # Start with lower priority
            "source": "pattern",
            "evidence": {
                "occurrences": occurrences,
                "win_rate": win_rate,
                "avg_pnl": pattern_stats.get("avg_pnl", 0),
            },
        }

    def get_summary(self) -> str:
        """Get a human-readable summary of rule performance."""
        lines = ["Rule Performance Summary:", "=" * 40]

        for rule_id, perf in sorted(
            self._performance.items(),
            key=lambda x: x[1].performance_impact,
            reverse=True,
        ):
            lines.append(
                f"{rule_id}: "
                f"impact={perf.performance_impact:.2f} "
                f"trades={perf.trades_since_active} "
                f"WR={perf.win_rate:.1%} "
                f"V/S={perf.violations}/{perf.saves}"
            )

        return "\n".join(lines)


class RuleValidator:
    """Validates rules for safety and consistency."""

    REQUIRED_RULE_TYPES = {RuleType.RISK}  # Must have at least one risk rule

    @staticmethod
    def validate_rule_text(text: str) -> tuple[bool, str]:
        """
        Validate that rule text is well-formed.

        Returns:
            Tuple of (valid, error_message)
        """
        if not text or len(text.strip()) < 10:
            return (False, "Rule text too short")

        if len(text) > 500:
            return (False, "Rule text too long (max 500 chars)")

        # Check for basic structure
        if not any(
            word in text.lower()
            for word in ["always", "never", "must", "should", "if", "when", "no", "avoid"]
        ):
            return (
                False,
                "Rule should contain action words (always, never, must, etc.)"
            )

        return (True, "")

    @staticmethod
    def validate_rule_set(rules: list[TradingRule]) -> tuple[bool, list[str]]:
        """
        Validate a complete rule set for consistency.

        Returns:
            Tuple of (valid, list of warnings/errors)
        """
        issues = []
        active_rules = [r for r in rules if r.active]

        # Check for required rule types
        active_types = {r.type for r in active_rules}
        missing_types = RuleValidator.REQUIRED_RULE_TYPES - active_types
        if missing_types:
            issues.append(f"Missing required rule types: {missing_types}")

        # Check for duplicate rules (similar text)
        texts = [r.text.lower() for r in active_rules]
        for i, text in enumerate(texts):
            for j, other_text in enumerate(texts[i + 1:], i + 1):
                # Simple similarity check
                if text in other_text or other_text in text:
                    issues.append(f"Possible duplicate rules: {rules[i].id} and {rules[j].id}")

        # Check for conflicting rules
        # (This is a simplified check - real implementation would be more sophisticated)
        has_never_trade = any("never trade" in r.text.lower() for r in active_rules)
        has_always_trade = any("always trade" in r.text.lower() for r in active_rules)
        if has_never_trade and has_always_trade:
            issues.append("Conflicting rules: both 'never trade' and 'always trade' present")

        return (len(issues) == 0, issues)
