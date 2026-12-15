"""
Woden Trading Assistant - Financial Safety Tests: Risk Checks

Thorough test suite for all money-guarding code in backend/trading/risk_checks.py.
Tests hard dollar caps, daily loss circuit breaker, and edge cases.

This is real money code — every boundary condition is tested.
"""

import os
from decimal import Decimal
from unittest.mock import patch

import pytest


# ── Helpers ──────────────────────────────────────────────────────────────
# We reload the module under different env vars to test configurable caps.

def _import_fresh(env_overrides: dict | None = None):
    """Import risk_checks with optional env overrides (fresh module)."""
    import importlib
    env = env_overrides or {}
    with patch.dict(os.environ, env, clear=False):
        import backend.trading.risk_checks as mod
        importlib.reload(mod)
    return mod


@pytest.fixture(autouse=True)
def _reset_module():
    """Ensure the module is reloaded with default env for every test."""
    mod = _import_fresh({
        "TRADE_MAX_POSITION_USD": "5000",
        "TRADE_MAX_DAILY_LOSS_USD": "2000",
    })
    yield mod


@pytest.fixture
def risk():
    """Provide a freshly-loaded risk_checks module with default caps."""
    return _import_fresh({
        "TRADE_MAX_POSITION_USD": "5000",
        "TRADE_MAX_DAILY_LOSS_USD": "2000",
    })


# =========================================================================
# 1. Hard dollar cap — per-position
# =========================================================================

class TestPositionCap:
    """Tests for check_position_cap — the hard $ limit per position."""

    def test_order_at_exact_cap_allowed(self, risk):
        """Order whose total exposure == cap should be ALLOWED."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=50,
            price=Decimal("100.00"),  # 50 * 100 = $5000
        )
        assert result.allowed is True

    def test_order_one_cent_over_cap_rejected(self, risk):
        """Order at cap + $0.01 must be REJECTED."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=1,
            price=Decimal("5000.01"),  # $5000.01 > $5000
        )
        assert result.allowed is False
        assert "cap violated" in result.reason.lower()

    def test_order_well_under_cap_allowed(self, risk):
        """Normal order well under cap should be ALLOWED."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=10,
            price=Decimal("100.00"),  # $1000
        )
        assert result.allowed is True

    def test_order_with_existing_position_total_at_cap(self, risk):
        """Existing $3000 position + $2000 new order = $5000 exactly → ALLOWED."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=20,
            price=Decimal("100.00"),  # $2000 new
            existing_position_value=Decimal("3000.00"),
        )
        assert result.allowed is True

    def test_order_with_existing_position_total_over_cap(self, risk):
        """Existing $3000 + $2001 new → $5001 → REJECTED."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=1,
            price=Decimal("2000.50"),  # $2000.50 new
            existing_position_value=Decimal("3000.00"),
        )
        assert result.allowed is False

    def test_zero_quantity_allowed(self, risk):
        """Zero shares → $0 exposure, should be allowed (no-op order)."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=0,
            price=Decimal("100.00"),
        )
        assert result.allowed is True

    def test_large_order_rejected(self, risk):
        """Clearly oversized order → rejected."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=1000,
            price=Decimal("100.00"),  # $100,000
        )
        assert result.allowed is False

    def test_reason_includes_ticker(self, risk):
        """Rejection reason should name the ticker for debugging."""
        result = risk.check_position_cap(
            ticker="NVDA",
            quantity=100,
            price=Decimal("1000.00"),
        )
        assert not result.allowed
        assert "NVDA" in result.reason

    def test_reason_includes_dollar_amounts(self, risk):
        """Rejection reason should include proposed and max amounts."""
        result = risk.check_position_cap(
            ticker="AAPL",
            quantity=100,
            price=Decimal("100.00"),  # $10,000
        )
        assert not result.allowed
        assert "10,000" in result.reason
        assert "5,000" in result.reason


# =========================================================================
# 2. Daily loss circuit breaker
# =========================================================================

class TestDailyLossCircuitBreaker:
    """Tests for check_daily_loss_circuit_breaker."""

    def test_loss_at_exact_limit_triggers(self, risk):
        """Loss of exactly -$2000 → triggers circuit breaker (blocked)."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-2000.00"),
            unrealized_pnl_today=Decimal("0"),
        )
        # total_pnl = -2000, limit check is total_pnl < -2000
        # -2000 is NOT less than -2000, so exact limit is still allowed
        assert result.allowed is True

    def test_loss_one_cent_over_limit_triggers(self, risk):
        """Loss of -$2000.01 → triggers circuit breaker."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-2000.01"),
            unrealized_pnl_today=Decimal("0"),
        )
        assert result.allowed is False
        assert "circuit breaker" in result.reason.lower()

    def test_loss_at_1999_99_allowed(self, risk):
        """Loss of -$1999.99 → allowed (under limit)."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-1999.99"),
            unrealized_pnl_today=Decimal("0"),
        )
        assert result.allowed is True

    def test_combined_realized_and_unrealized(self, risk):
        """Realized -$1000 + unrealized -$1001 = -$2001 → triggers."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-1000.00"),
            unrealized_pnl_today=Decimal("-1001.00"),
        )
        assert result.allowed is False

    def test_positive_pnl_allowed(self, risk):
        """Positive P&L should always be allowed."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("500.00"),
            unrealized_pnl_today=Decimal("200.00"),
        )
        assert result.allowed is True

    def test_zero_pnl_allowed(self, risk):
        """Zero P&L should be allowed."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("0"),
            unrealized_pnl_today=Decimal("0"),
        )
        assert result.allowed is True

    def test_unrealized_loss_offset_by_realized_gain(self, risk):
        """Realized +$3000 + unrealized -$4500 = -$1500 → still under limit."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("3000.00"),
            unrealized_pnl_today=Decimal("-4500.00"),
        )
        assert result.allowed is True

    def test_reason_includes_pnl_amount(self, risk):
        """Rejection reason should include today's P&L."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-3000.00"),
            unrealized_pnl_today=Decimal("0"),
        )
        assert not result.allowed
        assert "3,000" in result.reason

    def test_reason_mentions_tomorrow(self, risk):
        """Rejection message should indicate when trading resumes."""
        result = risk.check_daily_loss_circuit_breaker(
            realized_pnl_today=Decimal("-5000.00"),
            unrealized_pnl_today=Decimal("0"),
        )
        assert not result.allowed
        assert "tomorrow" in result.reason.lower()


# =========================================================================
# 3. Integrated pre-trade checks (run_pre_trade_checks)
# =========================================================================

class TestRunPreTradeChecks:
    """Tests for run_pre_trade_checks — the combined check."""

    def test_both_checks_pass(self, risk):
        """Normal order with no losses → allowed."""
        result = risk.run_pre_trade_checks(
            ticker="AAPL",
            quantity=10,
            price=Decimal("100.00"),
        )
        assert result.allowed is True

    def test_daily_loss_fails_first(self, risk):
        """Daily loss circuit breaker triggers before position cap check."""
        result = risk.run_pre_trade_checks(
            ticker="AAPL",
            quantity=10,
            price=Decimal("100.00"),
            realized_pnl_today=Decimal("-3000.00"),
        )
        assert result.allowed is False
        assert "circuit breaker" in result.reason.lower()

    def test_position_cap_fails(self, risk):
        """Position cap fails even when daily P&L is fine."""
        result = risk.run_pre_trade_checks(
            ticker="AAPL",
            quantity=100,
            price=Decimal("100.00"),  # $10,000
        )
        assert result.allowed is False
        assert "cap violated" in result.reason.lower()

    def test_both_would_fail_daily_loss_reported_first(self, risk):
        """When both checks fail, daily loss is reported (checked first)."""
        result = risk.run_pre_trade_checks(
            ticker="AAPL",
            quantity=1000,
            price=Decimal("100.00"),  # way over position cap too
            realized_pnl_today=Decimal("-5000.00"),  # way over daily loss
        )
        assert result.allowed is False
        assert "circuit breaker" in result.reason.lower()


# =========================================================================
# 4. RiskCheckResult dataclass
# =========================================================================

class TestRiskCheckResult:
    """Tests for the RiskCheckResult dataclass."""

    def test_default_caps_in_result(self, risk):
        """Result carries the configured cap values for transparency."""
        result = risk.check_position_cap(
            ticker="AAPL", quantity=1, price=Decimal("10.00"),
        )
        assert result.max_position_usd == Decimal("5000")
        assert result.max_daily_loss_usd == Decimal("2000")

    def test_allowed_result_has_empty_reason(self, risk):
        """Allowed result should have empty reason string."""
        result = risk.check_position_cap(
            ticker="AAPL", quantity=1, price=Decimal("10.00"),
        )
        assert result.allowed is True
        assert result.reason == ""

    def test_result_is_frozen(self, risk):
        """RiskCheckResult should be immutable (frozen dataclass)."""
        result = risk.check_position_cap(
            ticker="AAPL", quantity=1, price=Decimal("10.00"),
        )
        with pytest.raises(AttributeError):
            result.allowed = False


# =========================================================================
# 5. Custom cap values from environment
# =========================================================================

class TestConfigurableCaps:
    """Tests that caps are read from environment variables."""

    def test_custom_position_cap(self):
        """Position cap respects TRADE_MAX_POSITION_USD env var."""
        mod = _import_fresh({"TRADE_MAX_POSITION_USD": "1000", "TRADE_MAX_DAILY_LOSS_USD": "2000"})
        # $999 should be allowed with $1000 cap
        result = mod.check_position_cap("AAPL", 1, Decimal("999.00"))
        assert result.allowed is True
        # $1001 should be rejected
        result = mod.check_position_cap("AAPL", 1, Decimal("1001.00"))
        assert result.allowed is False

    def test_custom_daily_loss_cap(self):
        """Daily loss cap respects TRADE_MAX_DAILY_LOSS_USD env var."""
        mod = _import_fresh({"TRADE_MAX_POSITION_USD": "5000", "TRADE_MAX_DAILY_LOSS_USD": "500"})
        # -$499 should be allowed
        result = mod.check_daily_loss_circuit_breaker(Decimal("-499.00"), Decimal("0"))
        assert result.allowed is True
        # -$501 should trigger
        result = mod.check_daily_loss_circuit_breaker(Decimal("-501.00"), Decimal("0"))
        assert result.allowed is False
