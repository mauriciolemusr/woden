"""
Woden Trading Assistant - Position Sizer

Sizes positions within the hard cap based on conviction level,
available balance, and current exposure. Provides sizing context
to the agent so it can make informed order quantity decisions.
"""

import logging
import math
from dataclasses import dataclass
from decimal import Decimal

from backend.trading.risk_checks import TRADE_MAX_POSITION_USD

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SizingResult:
    """Position sizing recommendation for the agent."""

    max_position_usd: Decimal
    available_balance: Decimal
    current_exposure: Decimal
    suggested_max_quantity: int
    max_dollar_allocation: Decimal
    conviction_multiplier: float
    notes: str = ""


def compute_sizing(
    ticker: str,
    price: Decimal,
    conviction: float,
    available_balance: Decimal,
    current_exposure: Decimal = Decimal("0"),
) -> SizingResult:
    """
    Compute the recommended position size.

    The sizing formula:
    1. Start from the hard cap (TRADE_MAX_POSITION_USD).
    2. Subtract any existing exposure in this ticker.
    3. Scale by conviction (0.0–1.0):
       - conviction < 0.5  → allocate up to 30% of remaining room
       - conviction 0.5–0.7 → allocate up to 50%
       - conviction 0.7–0.9 → allocate up to 75%
       - conviction >= 0.9  → allocate up to 100%
    4. Never exceed available balance.

    Args:
        ticker: Symbol being sized.
        price: Current price per share.
        conviction: Agent's conviction level (0.0 to 1.0).
        available_balance: Cash / buying power available.
        current_exposure: Dollar value already held in this ticker.

    Returns:
        SizingResult with recommended quantity and supporting data.
    """
    conviction = max(0.0, min(1.0, conviction))

    # Room left under the hard cap for this ticker
    room_under_cap = max(Decimal("0"), TRADE_MAX_POSITION_USD - current_exposure)

    # Conviction-based scaling
    if conviction >= 0.9:
        multiplier = 1.0
    elif conviction >= 0.7:
        multiplier = 0.75
    elif conviction >= 0.5:
        multiplier = 0.50
    else:
        multiplier = 0.30

    # Dollar allocation = room * multiplier, but not more than balance
    max_dollar_allocation = min(
        room_under_cap * Decimal(str(multiplier)),
        available_balance,
    )

    # Convert to shares (round down to whole shares)
    if price > 0:
        suggested_max_quantity = int(max_dollar_allocation / price)
    else:
        suggested_max_quantity = 0

    notes = ""
    if current_exposure > 0:
        notes = f"Already holding ${current_exposure:,.2f} in {ticker}. "
    if max_dollar_allocation <= 0:
        notes += "No room for additional position."

    return SizingResult(
        max_position_usd=TRADE_MAX_POSITION_USD,
        available_balance=available_balance,
        current_exposure=current_exposure,
        suggested_max_quantity=suggested_max_quantity,
        max_dollar_allocation=max_dollar_allocation,
        conviction_multiplier=multiplier,
        notes=notes.strip(),
    )


def build_sizing_context(
    available_balance: Decimal,
    positions: list[dict] | None = None,
) -> dict:
    """
    Build the sizing context dict injected into the agent's system prompt.

    This gives the agent the numbers it needs to size orders properly.

    Args:
        available_balance: Current buying power / cash.
        positions: List of open position dicts (symbol, quantity, current_price, etc.).

    Returns:
        Dict with sizing parameters for the context builder.
    """
    total_exposure = Decimal("0")
    exposure_by_ticker: dict[str, Decimal] = {}

    if positions:
        for pos in positions:
            sym = pos.get("symbol", "").upper()
            qty = pos.get("quantity", 0)
            cur_price = pos.get("current_price") or pos.get("avg_cost", 0)
            value = Decimal(str(qty)) * Decimal(str(cur_price))
            total_exposure += value
            exposure_by_ticker[sym] = exposure_by_ticker.get(sym, Decimal("0")) + value

    return {
        "max_position_usd": float(TRADE_MAX_POSITION_USD),
        "available_balance": float(available_balance),
        "current_exposure": float(total_exposure),
        "exposure_by_ticker": {k: float(v) for k, v in exposure_by_ticker.items()},
    }
