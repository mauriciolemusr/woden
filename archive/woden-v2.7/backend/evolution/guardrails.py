"""
Woden Trading Assistant - Evolution Guardrails

Safety limits for persona evolution to prevent:
- Runaway self-modification
- Excessive risk-taking
- Rapid strategy churn

All persona/rule changes MUST pass through guardrails before application.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Any
import yaml
from pathlib import Path
import logging

logger = logging.getLogger(__name__)


@dataclass
class GuardrailConfig:
    """Configuration for evolution guardrails."""

    # Evolution limits
    max_confidence_change_per_cycle: float = 0.1
    min_trades_before_adjustment: int = 10
    max_rule_changes_per_week: int = 3
    max_trait_change_per_week: float = 0.15
    require_human_approval_for_major_changes: bool = True
    major_change_threshold: float = 0.2
    rollback_on_poor_performance: bool = True
    rollback_threshold_pct: float = -5.0

    # Trading limits
    max_position_size_pct: float = 0.35
    max_daily_loss: float = 2500.0
    max_drawdown_pct: float = 0.10
    max_concurrent_positions: int = 5
    min_confidence_to_propose: float = 0.65
    confirmation_timeout_seconds: int = 600
    max_proposals_per_hour: int = 5

    # Persona bounds
    min_risk_tolerance: float = 0.2
    max_risk_tolerance: float = 0.8
    min_confidence_threshold: float = 0.5
    max_confidence_threshold: float = 0.9

    @classmethod
    def from_yaml(cls, path: Path) -> "GuardrailConfig":
        """Load configuration from YAML file."""
        if not path.exists():
            return cls()

        with open(path) as f:
            data = yaml.safe_load(f) or {}

        evolution = data.get("evolution", {})
        trading = data.get("trading", {})
        persona = data.get("persona", {})

        return cls(
            max_confidence_change_per_cycle=evolution.get("max_confidence_change_per_cycle", 0.1),
            min_trades_before_adjustment=evolution.get("min_trades_before_adjustment", 10),
            max_rule_changes_per_week=evolution.get("max_rule_changes_per_week", 3),
            max_trait_change_per_week=evolution.get("max_trait_change_per_week", 0.15),
            require_human_approval_for_major_changes=evolution.get("require_human_approval_for_major_changes", True),
            major_change_threshold=evolution.get("major_change_threshold", 0.2),
            rollback_on_poor_performance=evolution.get("rollback_on_poor_performance", True),
            rollback_threshold_pct=evolution.get("rollback_threshold_pct", -5.0),
            max_position_size_pct=trading.get("max_position_size_pct", 0.35),
            max_daily_loss=trading.get("max_daily_loss", 2500.0),
            max_drawdown_pct=trading.get("max_drawdown_pct", 0.10),
            max_concurrent_positions=trading.get("max_concurrent_positions", 5),
            min_confidence_to_propose=trading.get("min_confidence_to_propose", 0.65),
            confirmation_timeout_seconds=trading.get("confirmation_timeout_seconds", 600),
            max_proposals_per_hour=trading.get("max_proposals_per_hour", 5),
            min_risk_tolerance=persona.get("min_risk_tolerance", 0.2),
            max_risk_tolerance=persona.get("max_risk_tolerance", 0.8),
            min_confidence_threshold=persona.get("min_confidence_threshold", 0.5),
            max_confidence_threshold=persona.get("max_confidence_threshold", 0.9),
        )


@dataclass
class GuardrailViolation:
    """Represents a guardrail violation."""
    guardrail: str
    message: str
    severity: str  # "warning", "error", "critical"
    current_value: Any
    limit_value: Any
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "guardrail": self.guardrail,
            "message": self.message,
            "severity": self.severity,
            "current_value": self.current_value,
            "limit_value": self.limit_value,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class GuardrailCheckResult:
    """Result of a guardrail check."""
    passed: bool
    violations: list[GuardrailViolation] = field(default_factory=list)
    warnings: list[GuardrailViolation] = field(default_factory=list)
    requires_human_approval: bool = False
    clamped_values: dict[str, Any] = field(default_factory=dict)


class EvolutionGuardrails:
    """
    Enforces safety limits on persona evolution.

    CRITICAL: All persona changes MUST pass through check_*() methods
    before being applied. This is the primary safeguard against
    runaway self-modification.
    """

    def __init__(self, config: Optional[GuardrailConfig] = None):
        """
        Initialize guardrails.

        Args:
            config: Guardrail configuration. Uses defaults if not provided.
        """
        self.config = config or GuardrailConfig()
        self._rule_changes_this_week: list[datetime] = []
        self._trait_changes_this_week: dict[str, list[tuple[datetime, float]]] = {}
        self._proposals_this_hour: list[datetime] = []

    def check_confidence_change(
        self,
        strategy: str,
        current_confidence: float,
        proposed_confidence: float,
        trade_count: int,
    ) -> GuardrailCheckResult:
        """
        Check if a confidence score change is allowed.

        Args:
            strategy: Strategy name
            current_confidence: Current confidence score
            proposed_confidence: Proposed new confidence
            trade_count: Number of trades for this strategy

        Returns:
            GuardrailCheckResult with pass/fail and any violations
        """
        violations = []
        warnings = []
        clamped = {}

        change = abs(proposed_confidence - current_confidence)

        # Check minimum trades
        if trade_count < self.config.min_trades_before_adjustment:
            violations.append(GuardrailViolation(
                guardrail="min_trades_before_adjustment",
                message=f"Need at least {self.config.min_trades_before_adjustment} trades before adjusting confidence",
                severity="error",
                current_value=trade_count,
                limit_value=self.config.min_trades_before_adjustment,
            ))

        # Check max change per cycle
        if change > self.config.max_confidence_change_per_cycle:
            # Clamp the change instead of rejecting
            direction = 1 if proposed_confidence > current_confidence else -1
            clamped_value = current_confidence + (direction * self.config.max_confidence_change_per_cycle)
            clamped["confidence"] = clamped_value

            warnings.append(GuardrailViolation(
                guardrail="max_confidence_change_per_cycle",
                message=f"Confidence change clamped from {change:.2%} to {self.config.max_confidence_change_per_cycle:.2%}",
                severity="warning",
                current_value=change,
                limit_value=self.config.max_confidence_change_per_cycle,
            ))

        # Check for major change requiring approval
        requires_approval = change > self.config.major_change_threshold and self.config.require_human_approval_for_major_changes

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
            warnings=warnings,
            requires_human_approval=requires_approval,
            clamped_values=clamped,
        )

    def check_trait_change(
        self,
        trait_name: str,
        current_value: float,
        proposed_value: float,
    ) -> GuardrailCheckResult:
        """
        Check if a trait change is allowed.

        Args:
            trait_name: Name of the trait
            current_value: Current trait value
            proposed_value: Proposed new value

        Returns:
            GuardrailCheckResult
        """
        violations = []
        warnings = []
        clamped = {}

        change = abs(proposed_value - current_value)

        # Clean up old trait changes
        self._cleanup_old_changes()

        # Check weekly trait change limit
        if trait_name not in self._trait_changes_this_week:
            self._trait_changes_this_week[trait_name] = []

        total_change_this_week = sum(
            abs(c[1]) for c in self._trait_changes_this_week[trait_name]
        )

        if total_change_this_week + change > self.config.max_trait_change_per_week:
            remaining = max(0, self.config.max_trait_change_per_week - total_change_this_week)
            if remaining > 0:
                direction = 1 if proposed_value > current_value else -1
                clamped_value = current_value + (direction * remaining)
                clamped[trait_name] = clamped_value

                warnings.append(GuardrailViolation(
                    guardrail="max_trait_change_per_week",
                    message=f"Trait change clamped to stay within weekly limit",
                    severity="warning",
                    current_value=total_change_this_week + change,
                    limit_value=self.config.max_trait_change_per_week,
                ))
            else:
                violations.append(GuardrailViolation(
                    guardrail="max_trait_change_per_week",
                    message=f"Weekly trait change limit reached for {trait_name}",
                    severity="error",
                    current_value=total_change_this_week,
                    limit_value=self.config.max_trait_change_per_week,
                ))

        # Check trait bounds based on trait name
        final_value = clamped.get(trait_name, proposed_value)

        if trait_name == "risk_tolerance":
            if final_value < self.config.min_risk_tolerance:
                clamped[trait_name] = self.config.min_risk_tolerance
                warnings.append(GuardrailViolation(
                    guardrail="min_risk_tolerance",
                    message="Risk tolerance clamped to minimum",
                    severity="warning",
                    current_value=final_value,
                    limit_value=self.config.min_risk_tolerance,
                ))
            elif final_value > self.config.max_risk_tolerance:
                clamped[trait_name] = self.config.max_risk_tolerance
                warnings.append(GuardrailViolation(
                    guardrail="max_risk_tolerance",
                    message="Risk tolerance clamped to maximum",
                    severity="warning",
                    current_value=final_value,
                    limit_value=self.config.max_risk_tolerance,
                ))

        if trait_name == "confidence_threshold":
            if final_value < self.config.min_confidence_threshold:
                clamped[trait_name] = self.config.min_confidence_threshold
                warnings.append(GuardrailViolation(
                    guardrail="min_confidence_threshold",
                    message="Confidence threshold clamped to minimum",
                    severity="warning",
                    current_value=final_value,
                    limit_value=self.config.min_confidence_threshold,
                ))
            elif final_value > self.config.max_confidence_threshold:
                clamped[trait_name] = self.config.max_confidence_threshold
                warnings.append(GuardrailViolation(
                    guardrail="max_confidence_threshold",
                    message="Confidence threshold clamped to maximum",
                    severity="warning",
                    current_value=final_value,
                    limit_value=self.config.max_confidence_threshold,
                ))

        # Check major change
        requires_approval = change > self.config.major_change_threshold and self.config.require_human_approval_for_major_changes

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
            warnings=warnings,
            requires_human_approval=requires_approval,
            clamped_values=clamped,
        )

    def check_rule_change(self) -> GuardrailCheckResult:
        """
        Check if a rule change is allowed.

        Returns:
            GuardrailCheckResult
        """
        violations = []

        # Clean up old changes
        self._cleanup_old_changes()

        if len(self._rule_changes_this_week) >= self.config.max_rule_changes_per_week:
            violations.append(GuardrailViolation(
                guardrail="max_rule_changes_per_week",
                message=f"Weekly rule change limit of {self.config.max_rule_changes_per_week} reached",
                severity="error",
                current_value=len(self._rule_changes_this_week),
                limit_value=self.config.max_rule_changes_per_week,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
            requires_human_approval=self.config.require_human_approval_for_major_changes,
        )

    def check_position_size(
        self,
        position_value: float,
        portfolio_value: float,
    ) -> GuardrailCheckResult:
        """
        Check if a position size is within limits.

        Args:
            position_value: Value of the position
            portfolio_value: Total portfolio value

        Returns:
            GuardrailCheckResult
        """
        violations = []
        clamped = {}

        if portfolio_value <= 0:
            violations.append(GuardrailViolation(
                guardrail="portfolio_value",
                message="Portfolio value must be positive",
                severity="error",
                current_value=portfolio_value,
                limit_value=0,
            ))
            return GuardrailCheckResult(passed=False, violations=violations)

        position_pct = position_value / portfolio_value

        if position_pct > self.config.max_position_size_pct:
            max_position = portfolio_value * self.config.max_position_size_pct
            clamped["position_value"] = max_position
            violations.append(GuardrailViolation(
                guardrail="max_position_size_pct",
                message=f"Position size {position_pct:.2%} exceeds maximum {self.config.max_position_size_pct:.2%}",
                severity="error",
                current_value=position_pct,
                limit_value=self.config.max_position_size_pct,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
            clamped_values=clamped,
        )

    def check_daily_loss(self, current_loss: float) -> GuardrailCheckResult:
        """
        Check if daily loss limit has been exceeded.

        Args:
            current_loss: Current daily loss (positive number = loss)

        Returns:
            GuardrailCheckResult
        """
        violations = []

        if current_loss >= self.config.max_daily_loss:
            violations.append(GuardrailViolation(
                guardrail="max_daily_loss",
                message=f"Daily loss ${current_loss:.2f} exceeds limit ${self.config.max_daily_loss:.2f}",
                severity="critical",
                current_value=current_loss,
                limit_value=self.config.max_daily_loss,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
        )

    def check_drawdown(
        self,
        current_value: float,
        peak_value: float,
    ) -> GuardrailCheckResult:
        """
        Check if drawdown limit has been exceeded.

        Args:
            current_value: Current portfolio value
            peak_value: Peak portfolio value

        Returns:
            GuardrailCheckResult
        """
        violations = []

        if peak_value <= 0:
            return GuardrailCheckResult(passed=True)

        drawdown = (peak_value - current_value) / peak_value

        if drawdown >= self.config.max_drawdown_pct:
            violations.append(GuardrailViolation(
                guardrail="max_drawdown_pct",
                message=f"Drawdown {drawdown:.2%} exceeds limit {self.config.max_drawdown_pct:.2%}",
                severity="critical",
                current_value=drawdown,
                limit_value=self.config.max_drawdown_pct,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
        )

    def check_proposal_rate(self) -> GuardrailCheckResult:
        """
        Check if proposal rate limit allows a new proposal.

        Returns:
            GuardrailCheckResult
        """
        violations = []

        # Clean up old proposals
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)
        self._proposals_this_hour = [
            p for p in self._proposals_this_hour if p > one_hour_ago
        ]

        if len(self._proposals_this_hour) >= self.config.max_proposals_per_hour:
            violations.append(GuardrailViolation(
                guardrail="max_proposals_per_hour",
                message=f"Hourly proposal limit of {self.config.max_proposals_per_hour} reached",
                severity="error",
                current_value=len(self._proposals_this_hour),
                limit_value=self.config.max_proposals_per_hour,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
        )

    def check_confidence_to_propose(self, confidence: float) -> GuardrailCheckResult:
        """
        Check if confidence is high enough to propose.

        Args:
            confidence: Confidence score for the proposal

        Returns:
            GuardrailCheckResult
        """
        violations = []

        if confidence < self.config.min_confidence_to_propose:
            violations.append(GuardrailViolation(
                guardrail="min_confidence_to_propose",
                message=f"Confidence {confidence:.2%} below minimum {self.config.min_confidence_to_propose:.2%}",
                severity="error",
                current_value=confidence,
                limit_value=self.config.min_confidence_to_propose,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
        )

    def check_concurrent_positions(self, current_count: int) -> GuardrailCheckResult:
        """
        Check if adding another position would exceed the limit.

        Args:
            current_count: Current number of open positions

        Returns:
            GuardrailCheckResult
        """
        violations = []

        if current_count >= self.config.max_concurrent_positions:
            violations.append(GuardrailViolation(
                guardrail="max_concurrent_positions",
                message=f"Position limit of {self.config.max_concurrent_positions} reached",
                severity="error",
                current_value=current_count,
                limit_value=self.config.max_concurrent_positions,
            ))

        return GuardrailCheckResult(
            passed=len(violations) == 0,
            violations=violations,
        )

    def record_rule_change(self) -> None:
        """Record that a rule change was made."""
        self._rule_changes_this_week.append(datetime.utcnow())

    def record_trait_change(self, trait_name: str, change_amount: float) -> None:
        """Record that a trait change was made."""
        if trait_name not in self._trait_changes_this_week:
            self._trait_changes_this_week[trait_name] = []
        self._trait_changes_this_week[trait_name].append(
            (datetime.utcnow(), change_amount)
        )

    def record_proposal(self) -> None:
        """Record that a proposal was made."""
        self._proposals_this_hour.append(datetime.utcnow())

    def _cleanup_old_changes(self) -> None:
        """Remove changes older than one week."""
        one_week_ago = datetime.utcnow() - timedelta(weeks=1)

        self._rule_changes_this_week = [
            c for c in self._rule_changes_this_week if c > one_week_ago
        ]

        for trait_name in list(self._trait_changes_this_week.keys()):
            self._trait_changes_this_week[trait_name] = [
                c for c in self._trait_changes_this_week[trait_name]
                if c[0] > one_week_ago
            ]
            if not self._trait_changes_this_week[trait_name]:
                del self._trait_changes_this_week[trait_name]

    def should_rollback(self, performance_since_change_pct: float) -> bool:
        """
        Check if performance warrants rollback.

        Args:
            performance_since_change_pct: Performance since last change as percentage

        Returns:
            True if rollback is recommended
        """
        if not self.config.rollback_on_poor_performance:
            return False
        return performance_since_change_pct <= self.config.rollback_threshold_pct
