"""
Woden Trading Assistant - Evolution Guardrails Unit Tests

Tests for the evolution guardrails in backend/evolution/guardrails.py
"""

import pytest
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import yaml

from backend.evolution.guardrails import (
    GuardrailConfig,
    GuardrailViolation,
    GuardrailCheckResult,
    EvolutionGuardrails,
)


class TestGuardrailConfig:
    """Tests for GuardrailConfig."""

    def test_default_config(self):
        """Test default configuration values."""
        config = GuardrailConfig()

        assert config.max_confidence_change_per_cycle == 0.1
        assert config.min_trades_before_adjustment == 10
        assert config.max_rule_changes_per_week == 3
        assert config.max_trait_change_per_week == 0.15
        assert config.max_position_size_pct == 0.35
        assert config.max_daily_loss == 2500.0
        assert config.min_confidence_to_propose == 0.65

    def test_custom_config(self):
        """Test custom configuration values."""
        config = GuardrailConfig(
            max_confidence_change_per_cycle=0.05,
            min_trades_before_adjustment=20,
            max_daily_loss=5000.0,
        )

        assert config.max_confidence_change_per_cycle == 0.05
        assert config.min_trades_before_adjustment == 20
        assert config.max_daily_loss == 5000.0

    def test_from_yaml(self):
        """Test loading config from YAML file."""
        yaml_content = """
evolution:
  max_confidence_change_per_cycle: 0.15
  min_trades_before_adjustment: 5
  max_rule_changes_per_week: 5

trading:
  max_position_size_pct: 0.25
  max_daily_loss: 3000

persona:
  min_risk_tolerance: 0.3
  max_risk_tolerance: 0.7
"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            f.write(yaml_content)
            f.flush()

            config = GuardrailConfig.from_yaml(Path(f.name))

            assert config.max_confidence_change_per_cycle == 0.15
            assert config.min_trades_before_adjustment == 5
            assert config.max_rule_changes_per_week == 5
            assert config.max_position_size_pct == 0.25
            assert config.max_daily_loss == 3000
            assert config.min_risk_tolerance == 0.3

    def test_from_yaml_missing_file(self):
        """Test loading from non-existent file returns defaults."""
        config = GuardrailConfig.from_yaml(Path("/nonexistent/path.yaml"))

        # Should return default values
        assert config.max_confidence_change_per_cycle == 0.1


class TestGuardrailViolation:
    """Tests for GuardrailViolation."""

    def test_create_violation(self):
        """Test creating a violation."""
        violation = GuardrailViolation(
            guardrail="max_daily_loss",
            message="Daily loss limit exceeded",
            severity="critical",
            current_value=3000.0,
            limit_value=2500.0,
        )

        assert violation.guardrail == "max_daily_loss"
        assert violation.severity == "critical"
        assert isinstance(violation.timestamp, datetime)

    def test_to_dict(self):
        """Test converting violation to dict."""
        violation = GuardrailViolation(
            guardrail="max_position_size_pct",
            message="Position too large",
            severity="error",
            current_value=0.40,
            limit_value=0.35,
        )

        data = violation.to_dict()

        assert data["guardrail"] == "max_position_size_pct"
        assert data["severity"] == "error"
        assert "timestamp" in data


class TestGuardrailCheckResult:
    """Tests for GuardrailCheckResult."""

    def test_passed_result(self):
        """Test a passing result."""
        result = GuardrailCheckResult(passed=True)

        assert result.passed
        assert len(result.violations) == 0
        assert not result.requires_human_approval

    def test_failed_result(self):
        """Test a failing result."""
        violation = GuardrailViolation(
            guardrail="test",
            message="Test violation",
            severity="error",
            current_value=1,
            limit_value=0,
        )
        result = GuardrailCheckResult(
            passed=False,
            violations=[violation],
        )

        assert not result.passed
        assert len(result.violations) == 1

    def test_result_with_clamped_values(self):
        """Test result with clamped values."""
        result = GuardrailCheckResult(
            passed=True,
            clamped_values={"confidence": 0.75},
        )

        assert result.clamped_values["confidence"] == 0.75


class TestEvolutionGuardrails:
    """Tests for EvolutionGuardrails."""

    def test_check_confidence_change_allowed(self):
        """Test allowed confidence change."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_confidence_change(
            strategy="momentum",
            current_confidence=0.70,
            proposed_confidence=0.75,  # 5% change, under 10% limit
            trade_count=15,  # Above minimum 10
        )

        assert result.passed

    def test_check_confidence_change_insufficient_trades(self):
        """Test confidence change blocked due to insufficient trades."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_confidence_change(
            strategy="momentum",
            current_confidence=0.70,
            proposed_confidence=0.75,
            trade_count=5,  # Below minimum 10
        )

        assert not result.passed
        assert any("trades" in v.message.lower() for v in result.violations)

    def test_check_confidence_change_clamped(self):
        """Test confidence change is clamped."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_confidence_change(
            strategy="momentum",
            current_confidence=0.70,
            proposed_confidence=0.90,  # 20% change, exceeds 10% limit
            trade_count=15,
        )

        # Should pass but with clamped value
        assert result.passed
        assert "confidence" in result.clamped_values
        # Should be clamped to 0.80 (0.70 + 0.10)
        assert result.clamped_values["confidence"] == pytest.approx(0.80, rel=0.01)

    def test_check_confidence_major_change_requires_approval(self):
        """Test major confidence change requires human approval."""
        config = GuardrailConfig(
            max_confidence_change_per_cycle=0.25,  # Allow larger changes
            major_change_threshold=0.2,
            require_human_approval_for_major_changes=True,
        )
        guardrails = EvolutionGuardrails(config)

        result = guardrails.check_confidence_change(
            strategy="momentum",
            current_confidence=0.50,
            proposed_confidence=0.75,  # 25% change, exceeds 20% threshold
            trade_count=15,
        )

        assert result.requires_human_approval

    def test_check_trait_change_allowed(self):
        """Test allowed trait change."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_trait_change(
            trait_name="patience",
            current_value=0.50,
            proposed_value=0.55,  # 5% change
        )

        assert result.passed

    def test_check_trait_change_exceeds_weekly_limit(self):
        """Test trait change exceeds weekly limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Record some previous changes
        guardrails.record_trait_change("patience", 0.10)
        guardrails.record_trait_change("patience", 0.05)

        result = guardrails.check_trait_change(
            trait_name="patience",
            current_value=0.50,
            proposed_value=0.55,  # Would exceed 15% weekly limit
        )

        # Should fail or be clamped
        if result.passed:
            assert "patience" in result.clamped_values
        else:
            assert any("weekly" in v.message.lower() for v in result.violations)

    def test_check_trait_bounds_risk_tolerance(self):
        """Test risk tolerance trait bounds."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Test lower bound
        result = guardrails.check_trait_change(
            trait_name="risk_tolerance",
            current_value=0.25,
            proposed_value=0.10,  # Below minimum 0.2
        )
        assert result.passed
        assert result.clamped_values.get("risk_tolerance") == 0.2

        # Test upper bound
        result = guardrails.check_trait_change(
            trait_name="risk_tolerance",
            current_value=0.75,
            proposed_value=0.90,  # Above maximum 0.8
        )
        assert result.passed
        assert result.clamped_values.get("risk_tolerance") == 0.8

    def test_check_rule_change_allowed(self):
        """Test allowed rule change."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_rule_change()

        assert result.passed

    def test_check_rule_change_exceeds_weekly_limit(self):
        """Test rule change exceeds weekly limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Record max number of changes
        for _ in range(3):
            guardrails.record_rule_change()

        result = guardrails.check_rule_change()

        assert not result.passed
        assert any("rule change limit" in v.message.lower() for v in result.violations)

    def test_check_position_size_allowed(self):
        """Test allowed position size."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_position_size(
            position_value=30000,
            portfolio_value=100000,  # 30% position
        )

        assert result.passed

    def test_check_position_size_exceeded(self):
        """Test position size exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_position_size(
            position_value=40000,
            portfolio_value=100000,  # 40% position, exceeds 35%
        )

        assert not result.passed
        assert "position_value" in result.clamped_values
        assert result.clamped_values["position_value"] == 35000

    def test_check_daily_loss_within_limit(self):
        """Test daily loss within limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_daily_loss(current_loss=2000)

        assert result.passed

    def test_check_daily_loss_exceeded(self):
        """Test daily loss exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_daily_loss(current_loss=3000)

        assert not result.passed
        assert any(v.severity == "critical" for v in result.violations)

    def test_check_drawdown_within_limit(self):
        """Test drawdown within limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_drawdown(
            current_value=95000,
            peak_value=100000,  # 5% drawdown
        )

        assert result.passed

    def test_check_drawdown_exceeded(self):
        """Test drawdown exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_drawdown(
            current_value=88000,
            peak_value=100000,  # 12% drawdown, exceeds 10%
        )

        assert not result.passed
        assert any(v.severity == "critical" for v in result.violations)

    def test_check_proposal_rate_allowed(self):
        """Test proposal rate within limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_proposal_rate()

        assert result.passed

    def test_check_proposal_rate_exceeded(self):
        """Test proposal rate exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Record max proposals
        for _ in range(5):
            guardrails.record_proposal()

        result = guardrails.check_proposal_rate()

        assert not result.passed

    def test_check_confidence_to_propose_allowed(self):
        """Test confidence to propose is allowed."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_confidence_to_propose(confidence=0.75)

        assert result.passed

    def test_check_confidence_to_propose_too_low(self):
        """Test confidence to propose is too low."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_confidence_to_propose(confidence=0.50)

        assert not result.passed

    def test_check_concurrent_positions_allowed(self):
        """Test concurrent positions within limit."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_concurrent_positions(current_count=3)

        assert result.passed

    def test_check_concurrent_positions_exceeded(self):
        """Test concurrent positions exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        result = guardrails.check_concurrent_positions(current_count=5)

        assert not result.passed

    def test_should_rollback_true(self):
        """Test should_rollback returns True for poor performance."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        assert guardrails.should_rollback(performance_since_change_pct=-6.0)

    def test_should_rollback_false(self):
        """Test should_rollback returns False for acceptable performance."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        assert not guardrails.should_rollback(performance_since_change_pct=-3.0)
        assert not guardrails.should_rollback(performance_since_change_pct=2.0)

    def test_should_rollback_disabled(self):
        """Test should_rollback respects configuration."""
        config = GuardrailConfig(rollback_on_poor_performance=False)
        guardrails = EvolutionGuardrails(config)

        assert not guardrails.should_rollback(performance_since_change_pct=-10.0)

    def test_cleanup_old_changes(self):
        """Test cleanup of old change records."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Simulate old changes (manually set timestamp)
        old_time = datetime.utcnow() - timedelta(weeks=2)
        guardrails._rule_changes_this_week = [old_time, old_time]
        guardrails._trait_changes_this_week = {
            "patience": [(old_time, 0.1)]
        }

        # Trigger cleanup
        guardrails._cleanup_old_changes()

        assert len(guardrails._rule_changes_this_week) == 0
        assert "patience" not in guardrails._trait_changes_this_week

    def test_record_methods(self):
        """Test record methods update internal state."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        guardrails.record_rule_change()
        assert len(guardrails._rule_changes_this_week) == 1

        guardrails.record_trait_change("patience", 0.05)
        assert len(guardrails._trait_changes_this_week["patience"]) == 1

        guardrails.record_proposal()
        assert len(guardrails._proposals_this_hour) == 1


class TestGuardrailsIntegration:
    """Integration tests for guardrails."""

    def test_full_confidence_update_flow(self):
        """Test complete flow of updating strategy confidence."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Check if change is allowed
        result = guardrails.check_confidence_change(
            strategy="momentum",
            current_confidence=0.70,
            proposed_confidence=0.78,
            trade_count=25,
        )

        assert result.passed

        # Get final value (possibly clamped)
        final_confidence = result.clamped_values.get("confidence", 0.78)
        assert final_confidence == 0.78

    def test_position_sizing_with_guardrails(self):
        """Test position sizing respects guardrails."""
        guardrails = EvolutionGuardrails(GuardrailConfig())
        portfolio = 100000

        # Try to size a position
        desired_position = 50000  # 50%, too large

        result = guardrails.check_position_size(
            position_value=desired_position,
            portfolio_value=portfolio,
        )

        if not result.passed:
            # Use clamped value
            max_position = result.clamped_values.get("position_value", desired_position)
            assert max_position == 35000  # 35% of portfolio

    def test_trading_halted_on_daily_loss(self):
        """Test trading is halted when daily loss exceeded."""
        guardrails = EvolutionGuardrails(GuardrailConfig())

        # Simulate accumulating losses
        losses = [500, 800, 700, 600]
        total_loss = sum(losses)

        result = guardrails.check_daily_loss(total_loss)

        # Should fail with critical severity
        assert not result.passed
        assert any(v.severity == "critical" for v in result.violations)
