"""
Woden v2 — Heartbeat Context Builder

Builds appropriate prompt framing and context dicts for each
heartbeat schedule type. Each schedule type gets a different
system instruction telling Woden what he should focus on.
"""

import logging
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from backend.config import config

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

Start by checking:
1. Index benchmarks — use get_index_quote for ^GSPC, ^IXIC, ^DJI to gauge \
overall market tone.
2. Market movers — use get_market_movers to see pre-market gainers/losers.
3. Industry rotation — use get_industry_performance to spot which industries \
are leading today.
4. Earnings calendar — who reports this week? Use get_earnings_calendar.
5. Watchlist technicals — run get_technical_indicators (RSI, SMA) on your \
watchlist. Flag overbought/oversold.
6. Quick prices — use get_fmp_quote to check current prices without broker.
7. Analyst consensus — use get_analyst_estimates and get_price_target for \
any stock you're considering. What does the Street think?
8. Pre-market moves and news — use get_company_news for watchlist names.
9. Earnings quality — use get_financial_statements for any recent reporters.

You MUST propose at least one trade suggestion with full rationale, \
entry/exit levels, and position sizing. Include the technicals and \
analyst consensus in your rationale. If nothing on the watchlist is \
compelling, use get_stock_screener to find something worth trading today.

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
This is a scheduled watchlist scan. For each watchlist symbol:
1. Check technicals — use get_technical_indicators for RSI and SMA. \
Flag any overbought (RSI>70) or oversold (RSI<30) signals.
2. Quick prices — use get_fmp_quote to check current levels.
3. Check earnings dates — use get_earnings_calendar to see if any \
watchlist names report within the next 7 days.
4. Check analyst activity — use get_analyst_recommendations to spot \
recent upgrades or downgrades.
5. Check price targets — use get_price_target to see upside/downside \
vs current price.
6. Financial health — use get_financial_scores to flag deteriorating \
fundamentals (Z-Score, Piotroski).
7. Smart money — use get_institutional_holdings to see if institutions \
are accumulating or reducing positions.

Update the watchlist file with your findings. If you find a strong \
setup, propose a trade. Otherwise just update the watchlist notes.""",

    "weekend_research": """\
It's the weekend — time for deeper research and reflection.

This is your opportunity to:
1. Review the past week's trades and results
2. Macro context — use get_treasury_rates to check the yield curve. \
Are rates rising or falling? What does that mean for equities?
3. Scan for new opportunities — use get_stock_screener with different \
criteria (high volume + low beta, oversold RSI, sector leaders). \
Use search_symbol to discover new names. Check get_ipo_calendar \
for upcoming IPOs worth watching.
4. Study sector + industry rotation — use get_sector_performance and \
get_industry_performance to see what's leading and lagging at both levels
5. Fund flows — use get_etf_holdings on sector ETFs (XLK, XLF, XLE) \
to understand what funds are holding
6. Check next week's earnings calendar — use get_earnings_calendar for \
the coming week. Any watchlist names reporting?
7. Deep-dive a few stocks — pull get_financial_statements, \
get_revenue_segmentation, get_analyst_estimates, get_price_target, \
and get_basic_financials on promising names
8. Institutional flow — use get_institutional_holdings to see who's \
accumulating. Smart money moves matter.
9. Growth screening — use get_financial_growth to compare growth rates \
across candidates
10. Management tone — use get_earnings_transcript on stocks you're \
considering to assess forward guidance
11. Financial health — use get_financial_scores (Z-Score, Piotroski) \
to filter for fundamentally strong companies
12. Update your strategy notes based on recent performance
13. Plan next week's focus areas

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

    # Pass broker connection status for context builder
    try:
        from backend.ai.tools.broker import _etrade_client
        context["broker_connected"] = _etrade_client is not None
    except ImportError:
        context["broker_connected"] = False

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

    # Add timestamp in user's local time
    user_tz = ZoneInfo(config.get("user.timezone", "America/Chicago"))
    now = datetime.now(user_tz).strftime("%A, %b %-d, %-I:%M %p %Z")
    return f"[Heartbeat: {schedule_type} | {now}]\n\n{prompt}"
