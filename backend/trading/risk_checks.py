"""
Woden Trading Assistant - Risk Checks

Hard dollar caps and daily loss circuit breaker.
Values read from environment at startup — CANNOT be changed via API or agent.
Validated BEFORE the approval gate: even if the user approves, the order is
rejected if it violates these caps.
"""

import logging
import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)

# -------------------------------------------------------------------------
# Hard caps — loaded once from environment, immutable at runtime
# -------------------------------------------------------------------------
TRADE_MAX_POSITION_USD = Decimal(
    os.environ.get("TRADE_MAX_POSITION_USD", "5000")
)
TRADE_MAX_DAILY_LOSS_USD = Decimal(
    os.environ.get("TRADE_MAX_DAILY_LOSS_USD", "2000")
)


@dataclass(frozen=True)
class RiskCheckResult:
    """Result of a pre-trade risk check."""
    allowed: bool
    reason: str = ""
    max_position_usd: Decimal = TRADE_MAX_POSITION_USD
    max_daily_loss_usd: Decimal = TRADE_MAX_DAILY_LOSS_USD


def check_position_cap(
    ticker: str,
    quantity: int,
    price: Decimal,
    existing_position_value: Decimal = Decimal("0"),
) -> RiskCheckResult:
    """
    Check whether a proposed trade violates the per-position dollar cap.

    Args:
        ticker: Symbol being traded.
        quantity: Number of shares in the new order.
        price: Estimated price per share.
        existing_position_value: Dollar value of existing position in this ticker.

    Returns:
        RiskCheckResult — allowed=True if within cap.
    """
    proposed_value = Decimal(str(quantity)) * price
    total_exposure = existing_position_value + proposed_value

    if total_exposure > TRADE_MAX_POSITION_USD:
        reason = (
            f"Position cap violated for {ticker}: "
            f"proposed ${proposed_value:,.2f} + existing ${existing_position_value:,.2f} "
            f"= ${total_exposure:,.2f} exceeds max ${TRADE_MAX_POSITION_USD:,.2f}"
        )
        logger.warning(f"Risk check BLOCKED: {reason}")
        return RiskCheckResult(allowed=False, reason=reason)

    return RiskCheckResult(allowed=True)


def check_daily_loss_circuit_breaker(
    realized_pnl_today: Decimal,
    unrealized_pnl_today: Decimal,
) -> RiskCheckResult:
    """
    Check whether today's combined P&L has breached the daily loss limit.

    Daily loss = today's realized + unrealized P&L. If total losses exceed
    the circuit breaker, no new trades are allowed for the rest of the day.

    Args:
        realized_pnl_today: Sum of realized P&L from today's closed trades.
        unrealized_pnl_today: Sum of unrealized P&L on open positions.

    Returns:
        RiskCheckResult — allowed=True if within daily loss limit.
    """
    total_pnl = realized_pnl_today + unrealized_pnl_today

    if total_pnl < -TRADE_MAX_DAILY_LOSS_USD:
        reason = (
            f"Daily loss circuit breaker triggered: "
            f"today's P&L ${total_pnl:+,.2f} "
            f"exceeds max loss -${TRADE_MAX_DAILY_LOSS_USD:,.2f}. "
            f"No new trades allowed until tomorrow."
        )
        logger.warning(f"Risk check BLOCKED: {reason}")
        return RiskCheckResult(allowed=False, reason=reason)

    return RiskCheckResult(allowed=True)


def run_pre_trade_checks(
    ticker: str,
    quantity: int,
    price: Decimal,
    existing_position_value: Decimal = Decimal("0"),
    realized_pnl_today: Decimal = Decimal("0"),
    unrealized_pnl_today: Decimal = Decimal("0"),
) -> RiskCheckResult:
    """
    Run all risk checks before a trade reaches the approval gate.

    Called by the agent tool executor for place_order BEFORE creating
    the approval proposal. Returns the first failing check, or allowed=True.

    Args:
        ticker: Symbol being traded.
        quantity: Number of shares.
        price: Estimated execution price.
        existing_position_value: Current dollar exposure in this ticker.
        realized_pnl_today: Today's realized P&L.
        unrealized_pnl_today: Today's unrealized P&L.

    Returns:
        RiskCheckResult with the outcome.
    """
    # 1. Daily loss circuit breaker
    daily_check = check_daily_loss_circuit_breaker(
        realized_pnl_today, unrealized_pnl_today
    )
    if not daily_check.allowed:
        return daily_check

    # 2. Per-position cap
    position_check = check_position_cap(
        ticker, quantity, price, existing_position_value
    )
    if not position_check.allowed:
        return position_check

    return RiskCheckResult(allowed=True)
