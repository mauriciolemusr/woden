"""
Woden v2.8 — Sector Concentration Check

Detects portfolio concentration risk (>70% in one sector).
Injected into position_check context. No new tools.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)


async def check_concentration(
    positions: list[dict[str, Any]],
) -> dict | None:
    """
    Returns concentration warning if >70% in one sector, else None.

    Args:
        positions: List of position dicts with 'symbol' and 'market_value' keys.

    Returns:
        Warning dict or None.
    """
    if len(positions) < 2:
        return None

    from backend.ai.tools.fmp import execute_get_company_profile

    sector_values: dict[str, float] = {}
    total_value = 0.0

    for pos in positions:
        symbol = pos.get("symbol", "")
        mv = float(pos.get("market_value", 0) or 0)
        if mv <= 0 or not symbol:
            continue

        total_value += mv

        try:
            profile = await execute_get_company_profile({"ticker": symbol})
            sector = profile.get("sector", "Unknown") or "Unknown"
        except Exception:
            sector = "Unknown"

        sector_values[sector] = sector_values.get(sector, 0) + mv

    if total_value <= 0:
        return None

    sector_breakdown = {s: round(v / total_value, 4) for s, v in sector_values.items()}
    dominant_sector = max(sector_breakdown, key=sector_breakdown.get)
    dominant_pct = sector_breakdown[dominant_sector]

    if dominant_pct < 0.70:
        return None

    return {
        "dominant_sector": dominant_sector,
        "sector_pct": dominant_pct,
        "warning": f"{dominant_pct:.0%} {dominant_sector} — correlated drawdown risk",
        "sector_breakdown": sector_breakdown,
    }
