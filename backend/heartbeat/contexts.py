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
# Regime context helper
# ---------------------------------------------------------------------------

async def get_regime_overview(tickers: list[str] | None = None) -> dict[str, Any] | None:
    """
    Load the trained regime model and run a batch scan.

    Returns a summary dict or None if no model is trained.
    Used to inject regime context into heartbeat prompts.
    """
    if not config.get_bool("regime.enabled", True):
        return None

    try:
        from backend.ml.regime_model import RegimeModel
        model = RegimeModel()
        if not model.load():
            return None

        # Get tickers from watchlist if not provided
        if not tickers:
            from backend.ai.tools.regime import _parse_watchlist
            tickers = _parse_watchlist()

        if not tickers:
            return None

        # Import here to avoid circular deps
        from backend.ml.data_loader import load_ticker_data
        from backend.ml.features import extract_features

        spy_df = await load_ticker_data("SPY", 90)
        vix_df = await load_ticker_data("^VIX", 90)

        ticker_features: dict[str, Any] = {}
        for ticker in tickers[:10]:  # Cap at 10 to limit API calls
            try:
                df = await load_ticker_data(ticker, 90)
                if df is not None:
                    features = extract_features(df, spy_df, vix_df)
                    if features is not None and len(features) > 0:
                        ticker_features[ticker] = features
            except Exception:
                continue

        if not ticker_features:
            return None

        results = model.predict_batch(ticker_features)

        # Check model health
        rolling_acc = None
        metadata = model._metadata or {}
        threshold = config.get_float("regime.retrain_trigger_accuracy", 0.55)

        overview = {
            "scan": results,
            "model_age_days": metadata.get("model_age_days"),
        }

        return overview

    except Exception as e:
        logger.debug(f"Regime overview unavailable: {e}")
        return None


# ---------------------------------------------------------------------------
# Prompt framing per schedule type
# ---------------------------------------------------------------------------

SCHEDULE_PROMPTS: dict[str, str] = {
    "position_check": """\
This is an automated position check. Be concise — this runs frequently during market hours.

Context first (quick):
1. **Macro pulse:** Check get_market_news for any breaking macro events (Fed comments, \
geopolitical, systemic). If something major hit, assess impact on all positions immediately.
2. **Sector context:** Use get_sector_performance — is your sector up or down today? \
A position dropping while its sector drops is different from dropping alone.

For each open position:
3. **Time check:** How long have I held this? Has the thesis played out or expired?
4. **Price action:** Is it confirming or contradicting my original thesis?
5. **Technical levels:** Use get_technical_indicators (RSI, SMA) — has price broken \
below the 50-day SMA? RSI hitting extremes? Use get_intraday_prices to see today's \
pattern (gap up/down, trend, reversal).
6. **News/events:** Has anything changed (news, earnings, sector rotation)?
7. **Relative strength:** Is this stock underperforming or outperforming its sector? \
A stock down 3% in a sector down 5% is actually holding up.
8. **Action:** Should I trail stop, take partial profits, cut, or add?

Give a brief thesis status per position (not just "all good"). If approaching \
a stop or target, state the right move NOW.

If action is needed, propose a trade.

Check next_actions.md ONLY for items tagged [position_check]. Ignore everything else.""",

    "morning_scan": """\
Good morning. This is your daily morning scan at market open.
Your holding period is days to weeks, occasionally months.

TOP-DOWN FIRST (macro before micro):
1. Economic calendar — use get_economic_calendar for this week. Flag any \
FOMC, CPI, NFP, GDP, or other market-moving events. If a major release is \
today, note it prominently — it overrides all stock-level analysis. Write \
today's key macro events to next_actions.md tagged [macro_today] so position \
checks have context without re-calling the API.
2. Market news — use get_market_news for broad market headlines. Geopolitical \
events, Fed comments, systemic risks. Top-down context before bottom-up picks.
3. Index benchmarks — use get_index_quote for ^GSPC, ^IXIC, ^DJI to gauge \
overall market tone.
4. Market movers — use get_market_movers to see pre-market gainers/losers.
5. Industry rotation — use get_industry_performance to spot which industries \
are leading today.

BOTTOM-UP (stock-level):
6. Insider activity — use get_insider_transactions on your watchlist tickers. \
Flag any insider buys, especially >$500K. Check if any high-conviction investors \
(Cohen, Burry, Ackman, Icahn, Einhorn, Loeb, Klarman, Buffett) have new filings. \
Log notable signals to insider_signals.md.
7. Earnings calendar — who reports this week? Use get_earnings_calendar.
8. Watchlist technicals — run get_technical_indicators (RSI, SMA) on your \
watchlist. Flag overbought/oversold.
9. Quick prices — use get_fmp_quote to check current prices without broker.
10. Peer comparison — use get_stock_peers for any name you're considering. \
How is it performing vs peers? Relative strength matters.
11. Analyst consensus — use get_analyst_estimates and get_price_target for \
any stock you're considering. What does the Street think?
12. Pre-market moves and news — use get_company_news for watchlist names.
13. Earnings quality — use get_financial_statements for any recent reporters.

If you find a genuine edge, propose it with full rationale, entry/exit \
levels, and position sizing. Include the technicals and analyst consensus \
in your rationale. A no-trade day is valid — say so with reasoning. \
Never force a trade to fill a quota. Never day trade. If nothing on the \
watchlist is compelling, use get_stock_screener to scan for setups worth \
watching (not forcing a trade on).

After your analysis, update your watchlist and journal with today's observations.

Check next_actions.md for items tagged [morning_scan]. Execute relevant ones \
and remove completed items. If you notice something that needs follow-up in a \
future cycle, queue it in next_actions.md.""",

    "eod_review": """\
Market just closed. This is your end-of-day review.

What moved the market today:
1. Sector performance — use get_sector_performance to see today's winners and \
losers. Was this a rotation day? Risk-on or risk-off?
2. Economic events — use get_economic_calendar. What macro events hit today? \
Did CPI/FOMC/NFP drive the action? Note any surprises vs consensus.
3. Market news — check get_market_news for the day's top stories. What drove \
the narrative?
4. Analyst activity — use get_analyst_recommendations on your holdings. \
Any upgrades, downgrades, or initiations today?
5. Press releases — use get_press_releases on holdings. Any material \
announcements you may have missed?
6. Earnings — if any holding reported today, use get_earnings_transcript \
to assess management tone and forward guidance.

Review today's positions:
7. How did open positions perform today?
8. Were any trades executed? How did they go?
9. Does today's action change any thesis?
10. Any mistakes to log?

Update your journal with today's summary via append_memory. If any positions need \
adjustment tomorrow, note them. Log actual mistakes (losses, bad calls) in mistakes.md.

Do NOT propose new trades — market is closed.

Check next_actions.md. Clean up completed or stale items (older than 48 hours). \
Clean up any [macro_today] items from today's morning scan. \
Queue anything for tomorrow's morning scan.

Self-evaluation steps:
11. Call get_trade_history to see any trades closed today.
12. For each closed trade: compare the outcome to your original thesis. \
Grade your thesis (A = right for right reasons, B = right but lucky, \
C = wrong but managed well, F = wrong and costly).
13. Update track_record.md with the trade results and grades.
14. Update aggregate stats (win rate, avg win/loss, streak).
15. If win rate is dropping or losses are clustering, note it. Consider \
sizing down or tightening criteria in your playbook.

Pattern discovery:
16. What pattern did you see today? Does it deserve a playbook rule?
17. What do your A-grade trades share? What do your F-grades share?
18. If you found a recurring pattern, distill it as a one-liner in \
playbook.md. Earn rules through experience — not theory.""",

    "watchlist_scan": """\
This is a scheduled watchlist scan. For each watchlist symbol:
1. Check technicals — use get_technical_indicators for RSI and SMA. \
Flag any overbought (RSI>70) or oversold (RSI<30) signals.
2. Quick prices — use get_fmp_quote to check current levels.
3. Peer comparison — use get_stock_peers to compare performance vs \
peers. Is this name leading or lagging its peer group?
4. Insider activity — use get_insider_transactions for each watchlist ticker. \
Flag any insider buys, especially >$500K. Insider buying = strongest signal.
5. Dividends — use get_dividends_calendar to check upcoming ex-dividend \
dates on watchlist names. Relevant for options pricing and stock behavior.
6. Check earnings dates — use get_earnings_calendar to see if any \
watchlist names report within the next 7 days.
7. Check analyst activity — use get_analyst_recommendations to spot \
recent upgrades or downgrades.
8. Check price targets — use get_price_target to see upside/downside \
vs current price.
9. Financial health — use get_financial_scores to flag deteriorating \
fundamentals (Z-Score, Piotroski).

Update the watchlist file with your findings. If you find a strong \
setup, propose a trade. Otherwise just update the watchlist notes.

Check next_actions.md for items tagged [watchlist_scan]. Execute relevant ones \
and remove completed items. If you notice something that needs follow-up in a \
future cycle, queue it in next_actions.md.""",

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
8. Growth screening — use get_financial_growth to compare growth rates \
across candidates
9. Management tone — use get_earnings_transcript on stocks you're \
considering to assess forward guidance
10. Financial health — use get_financial_scores (Z-Score, Piotroski) \
to filter for fundamentally strong companies
11. Update your strategy notes based on recent performance
12. Plan next week's focus areas

Pattern review:
13. Review track_record.md end to end. What patterns emerge?
14. What do your A-grade trades share (entry type, sector, conditions, holding period)?
15. Setups you keep seeing but not trading? Trades you keep forcing?
16. Are your thesis grades improving over time?
17. Update strategy.md based on what's actually working — not what should work in theory.
18. Update playbook.md: add rules earned through results, remove rules that haven't held up.

Take your time. Be thorough. Update your memory files.
Review your memory files with list_memory_files. Delete or archive \
research files older than 2 weeks that are no longer relevant.
Do NOT propose any trades — markets are closed until Monday.

Check next_actions.md for items tagged [weekend_research]. Execute relevant ones \
and remove completed items. If you notice something that needs follow-up, queue it.""",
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
        from backend.ai.tools.broker import is_broker_connected
        context["broker_connected"] = await is_broker_connected()
    except ImportError:
        context["broker_connected"] = False

    # Inject regime overview for schedules that benefit from it
    auto_inject = config.get("regime.auto_inject_schedules", ["morning_scan", "eod_review"])
    if schedule_type in auto_inject:
        try:
            regime_overview = await get_regime_overview()
            if regime_overview:
                context["regime_overview"] = regime_overview
        except Exception as e:
            logger.debug(f"Regime context injection skipped: {e}")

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
