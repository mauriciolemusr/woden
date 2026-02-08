"""
Woden v2 — Heartbeat Context Builder

Builds appropriate prompt framing and context dicts for each
heartbeat schedule type. Each schedule type gets a different
system instruction telling Woden what he should focus on.
"""

import logging
from datetime import datetime, timezone
from typing import Any

from backend.heartbeat.memory_loader import load_memory_for_schedule

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Prompt framing per schedule type
# ---------------------------------------------------------------------------

SCHEDULE_PROMPTS: dict[str, str] = {
    "position_check": """\
This is an automated position check. Review current open positions for:
- Any that have hit or are approaching stop loss levels
- Any that have hit or are approaching take profit targets
- Significant price moves that warrant attention
- News or events that affect held positions

If action is needed, propose a trade. Otherwise, briefly confirm positions are fine.
Be concise — this runs every 60 seconds during market hours.""",

    "morning_scan": """\
Good morning. This is your daily morning scan at market open.

Your primary job right now: find at least ONE actionable trade idea.

Review your watchlist, check pre-market moves, scan for opportunities.
Consider: earnings, sector rotation, technical setups, momentum shifts.

You MUST propose at least one trade suggestion with full rationale, \
entry/exit levels, and position sizing. If nothing on the watchlist is \
compelling, look beyond it — find something worth trading today.

After your trade suggestion(s), update your watchlist and journal \
with today's observations.""",

    "eod_review": """\
Market just closed. This is your end-of-day review.

Review today's activity:
1. How did open positions perform today?
2. Were any trades executed? How did they go?
3. What moved the market today and does it change your thesis?
4. Any mistakes to log?

Update your journal with today's summary. If any positions need \
adjustment tomorrow, note them. If you learned something, update \
your strategy notes or mistakes file.

Do NOT propose new trades — market is closed.""",

    "watchlist_scan": """\
This is a scheduled watchlist scan. Review your current watchlist for:
- New technical setups developing
- Earnings dates approaching
- Significant volume or momentum changes
- Symbols that should be added or removed

Update the watchlist file with any changes. If you find a strong \
setup, propose a trade. Otherwise just update the watchlist notes.""",

    "weekend_research": """\
It's the weekend — time for deeper research and reflection.

This is your opportunity to:
1. Review the past week's trades and results
2. Research new opportunities beyond the current watchlist
3. Study sector trends, macro themes, or emerging catalysts
4. Update your strategy notes based on recent performance
5. Plan next week's focus areas

Take your time. Be thorough. Update your memory files.
Do NOT propose any trades — markets are closed until Monday.""",
}


# ---------------------------------------------------------------------------
# Context builder
# ---------------------------------------------------------------------------

async def build_heartbeat_context(
    schedule_type: str,
    positions: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    market_state: dict[str, Any] | None = None,
    recent_pnl: float | None = None,
) -> dict[str, Any]:
    """
    Build the full context dict for a heartbeat agent call.

    This is passed to run_agent() as the `context` parameter.
    The prompt framing is passed as the `user_message`.

    Args:
        schedule_type: One of position_check, morning_scan, eod_review,
                      watchlist_scan, weekend_research.
        positions: Open positions from broker.
        account: Account balance info from broker.
        market_state: Market open/close status.
        recent_pnl: Recent realized P&L for tone calibration.

    Returns:
        Context dict compatible with run_agent().
    """
    # Load the right memory files for this schedule type
    memory_files = load_memory_for_schedule(schedule_type)

    context: dict[str, Any] = {
        "memory_files": memory_files,
        "heartbeat_type": schedule_type,
    }

    if positions is not None:
        context["positions"] = positions
    if account is not None:
        context["account"] = account
    if market_state is not None:
        context["market_state"] = market_state
    if recent_pnl is not None:
        context["recent_pnl"] = recent_pnl

    return context


def get_heartbeat_prompt(schedule_type: str) -> str:
    """
    Get the user-message prompt for a heartbeat schedule type.

    Args:
        schedule_type: One of the keys in SCHEDULE_PROMPTS.

    Returns:
        The prompt string to pass as user_message to run_agent().
    """
    prompt = SCHEDULE_PROMPTS.get(schedule_type)
    if not prompt:
        logger.warning(f"Unknown schedule type '{schedule_type}', using generic prompt")
        prompt = f"This is an automated {schedule_type} heartbeat cycle. Analyze current conditions and report."

    # Add timestamp
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"[Heartbeat: {schedule_type} | {now}]\n\n{prompt}"
