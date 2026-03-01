"""
Woden Trading Assistant - Tool Registry

Exports ALL_TOOL_SCHEMAS and TOOL_EXECUTORS for use by the agent core loop.

Usage:
    from backend.ai.tools import ALL_TOOL_SCHEMAS, TOOL_EXECUTORS

    result = await run_agent(
        user_message="...",
        tools=ALL_TOOL_SCHEMAS,
        tool_executors=TOOL_EXECUTORS,
        ...
    )
"""

from backend.ai.tools.alerts import ALERTS_TOOL_SCHEMAS, ALERTS_TOOL_EXECUTORS
from backend.ai.tools.analytics import ANALYTICS_TOOL_SCHEMAS, ANALYTICS_TOOL_EXECUTORS
from backend.ai.tools.auth import AUTH_TOOL_SCHEMAS, AUTH_TOOL_EXECUTORS
from backend.ai.tools.broker import BROKER_TOOL_SCHEMAS, BROKER_TOOL_EXECUTORS
from backend.ai.tools.conviction import CONVICTION_TOOL_SCHEMAS, CONVICTION_TOOL_EXECUTORS
from backend.ai.tools.fmp import FMP_TOOL_SCHEMAS, FMP_TOOL_EXECUTORS
from backend.ai.tools.market import MARKET_TOOL_SCHEMAS, MARKET_TOOL_EXECUTORS
from backend.ai.tools.memory import MEMORY_TOOL_SCHEMAS, MEMORY_TOOL_EXECUTORS
from backend.ai.tools.messaging import MESSAGING_TOOL_SCHEMAS, MESSAGING_TOOL_EXECUTORS
from backend.ai.tools.mimir import MIMIR_TOOL_SCHEMAS, make_mimir_executor
from backend.ai.tools.options_flow import OPTIONS_FLOW_TOOL_SCHEMAS, OPTIONS_FLOW_TOOL_EXECUTORS
from backend.ai.tools.ravens import RAVEN_TOOL_SCHEMAS, RAVEN_TOOL_EXECUTORS
from backend.ai.tools.regime import REGIME_TOOL_SCHEMAS, REGIME_TOOL_EXECUTORS
from backend.ai.tools.research import RESEARCH_TOOL_SCHEMAS, make_research_executor
from backend.ai.tools.scheduling import SCHEDULING_TOOL_SCHEMAS, SCHEDULING_TOOL_EXECUTORS

# ---------------------------------------------------------------------------
# FMP tool split: "fast" tools stay on main agent, "deep" tools go to subagent only
# ---------------------------------------------------------------------------

# Fast tools: quick-glance data a trader needs mid-decision (low latency matters)
_FMP_FAST_TOOLS: set[str] = {
    "get_fmp_quote",
    "get_company_news",
    "get_technical_indicators",
    "get_intraday_prices",
    "get_market_movers",
    "get_sector_performance",
    "get_industry_performance",
    "get_index_quote",
    "get_economic_calendar",
    "get_earnings_calendar",
    "get_analyst_recommendations",
    "get_historical_prices",
    "get_market_news",
    "get_treasury_rates",
    "get_stock_screener",
    "search_symbol",
    # Watchlist-level tools
    "scan_watchlist_insiders",
    "get_raven_options_flow",
}

# Split FMP schemas: fast ones for main agent, all for research subagent
_FMP_FAST_SCHEMAS = [s for s in FMP_TOOL_SCHEMAS if s["name"] in _FMP_FAST_TOOLS]
_FMP_FAST_EXECUTORS = {k: v for k, v in FMP_TOOL_EXECUTORS.items() if k in _FMP_FAST_TOOLS}

ALL_TOOL_SCHEMAS: list[dict] = [
    *AUTH_TOOL_SCHEMAS,
    *BROKER_TOOL_SCHEMAS,
    *MARKET_TOOL_SCHEMAS,
    *MEMORY_TOOL_SCHEMAS,
    *MESSAGING_TOOL_SCHEMAS,
    *_FMP_FAST_SCHEMAS,  # Only fast FMP tools on main agent
    *REGIME_TOOL_SCHEMAS,
    *SCHEDULING_TOOL_SCHEMAS,
    *CONVICTION_TOOL_SCHEMAS,
    *ALERTS_TOOL_SCHEMAS,
    *OPTIONS_FLOW_TOOL_SCHEMAS,
    *RAVEN_TOOL_SCHEMAS,
    *ANALYTICS_TOOL_SCHEMAS,
]

TOOL_EXECUTORS: dict = {
    **AUTH_TOOL_EXECUTORS,
    **BROKER_TOOL_EXECUTORS,
    **MARKET_TOOL_EXECUTORS,
    **MEMORY_TOOL_EXECUTORS,
    **MESSAGING_TOOL_EXECUTORS,
    **_FMP_FAST_EXECUTORS,  # Only fast FMP executors on main agent
    **REGIME_TOOL_EXECUTORS,
    **SCHEDULING_TOOL_EXECUTORS,
    **CONVICTION_TOOL_EXECUTORS,
    **ALERTS_TOOL_EXECUTORS,
    **OPTIONS_FLOW_TOOL_EXECUTORS,
    **RAVEN_TOOL_EXECUTORS,
    **ANALYTICS_TOOL_EXECUTORS,
}

# Research subagent: gets ALL FMP tools (fast + deep)
_research_executor = make_research_executor(
    fmp_tool_schemas=FMP_TOOL_SCHEMAS,  # Full set for subagent
    fmp_tool_executors=FMP_TOOL_EXECUTORS,  # Full set for subagent
)
ALL_TOOL_SCHEMAS.extend(RESEARCH_TOOL_SCHEMAS)
TOOL_EXECUTORS["research_company"] = _research_executor

# Deep FMP executors still registered for internal use by Mimir/Ravens/subagents
# (they access FMP_TOOL_EXECUTORS directly, not TOOL_EXECUTORS)
# But also register them so Mimir's exclusion-based filtering still works
for _name, _exec in FMP_TOOL_EXECUTORS.items():
    if _name not in TOOL_EXECUTORS:
        TOOL_EXECUTORS[_name] = _exec

# Mimir: register after base tools are built (needs access to tool registry)
# debate_mimir is retired — consult_mimir and stress_test_mimir remain.
_mimir_consult, _mimir_stress = make_mimir_executor(
    tool_executors=TOOL_EXECUTORS,
    all_tool_schemas=ALL_TOOL_SCHEMAS,
)
ALL_TOOL_SCHEMAS.extend(MIMIR_TOOL_SCHEMAS)
TOOL_EXECUTORS["consult_mimir"] = _mimir_consult
TOOL_EXECUTORS["stress_test_mimir"] = _mimir_stress

# Tools that require an authenticated broker connection.
# get_quote and get_technicals depend on the QuoteProvider which needs the
# broker client (E*Trade is the only quote source).
BROKER_REQUIRED_TOOLS = {
    "get_positions", "get_account_balance", "place_order", "place_option_order",
    "get_quote", "get_technicals",
    "get_order_history", "get_transactions", "get_option_chain",
    "get_option_expiry_dates", "lookup_symbol", "cancel_order",
    "scan_options_flow",
}

# Tool subsets for heartbeat schedule types — reduces input tokens per call.
# None = full set (no filtering).
SCHEDULE_TOOL_SETS: dict[str, set[str] | None] = {
    "position_check": {
        # v2.7: Expanded with critical context for decision-making
        "get_positions", "get_account_balance", "get_fmp_quote",
        "get_technical_indicators", "get_intraday_prices",
        "get_company_news",
        "read_memory", "write_memory", "append_memory",
        "place_order", "place_option_order",
        "send_telegram_message",
        # B7: earnings awareness
        "get_earnings_calendar", "get_analyst_recommendations",
        # v2.7: regime awareness during active trading
        "get_regime",
        # v2.7: macro pulse — SPY/QQQ/VIX context
        "get_index_quote",
        # v2.7: sector context for position decisions
        "get_sector_performance",
        # v2.7: pipeline awareness during trading
        "manage_conviction", "compute_signal_score",
        # v2.7: smart money flow on open positions
        "scan_options_flow",
    },
    "eod_review": {
        "get_positions", "get_account_balance", "get_quote", "get_technicals",
        "get_company_news", "get_fmp_quote", "get_market_movers",
        "get_index_quote", "get_historical_prices",
        "read_memory", "write_memory", "list_memory_files", "get_trade_history",
        "search_memory", "append_memory", "delete_memory", "log_trade_outcome",
        "get_regime", "batch_regime_scan", "evaluate_regime_model",
        # v2.1: expanded — sector context, macro events, analyst activity
        "get_sector_performance", "get_economic_calendar",
        "get_analyst_recommendations",
        # v2.2: custom scheduling — EOD may propose prep sessions for tomorrow
        "schedule_heartbeat",
        "send_telegram_message",
        # v2.2: Mimir pre-trade verification
        "consult_mimir",
        # v2.3: conviction pipeline + alerts
        "manage_conviction", "set_alert",
        # v2.4: options flow scanner
        "scan_options_flow",
        # v2.6: research subagent for deep dives during EOD
        "research_company",
        # v2.7: statistical trade analysis
        "analyze_track_record",
        # v2.7: signal score for pipeline items
        "compute_signal_score",
    },
    "memory_tidy": {
        "list_memory_files", "read_memory", "write_memory",
        "append_memory", "delete_memory", "search_memory",
        "send_telegram_message",
        # v2.3: pipeline cleanup during tidy
        "manage_conviction",
    },
    # morning_scan, watchlist_scan, weekend_research → full set (None = all tools)
    # Note: full set includes Ravens tools (dispatch_all_ravens, dispatch_raven,
    #       list_ravens, read_raven_report, manage_raven) for research cycles.
    # v2.6: research_company available for deep dives during scans.
}

# Tools that require user interaction — never available to autonomous heartbeat runs.
# write_persona_memory requires the user to be present (editing persona/ files together).
INTERACTIVE_TOOLS: set[str] = {"reauthenticate_etrade", "write_persona_memory"}


def get_tools_for_schedule(
    schedule_type: str, broker_connected: bool = False
) -> tuple[list[dict], dict]:
    """Return tools filtered for a specific heartbeat schedule type.

    Applies availability filtering first (broker/FMP), then narrows to the
    subset relevant for the schedule type to reduce input token cost.
    Always excludes INTERACTIVE_TOOLS (require user presence).
    """
    schemas, executors = get_available_tools(broker_connected=broker_connected)

    # Always exclude interactive tools from autonomous heartbeat runs
    schemas = [s for s in schemas if s["name"] not in INTERACTIVE_TOOLS]
    executors = {k: v for k, v in executors.items() if k not in INTERACTIVE_TOOLS}

    allowed = SCHEDULE_TOOL_SETS.get(schedule_type)
    if allowed is None:
        return schemas, executors  # Full set for research-heavy schedules

    schemas = [s for s in schemas if s["name"] in allowed]
    executors = {k: v for k, v in executors.items() if k in allowed}
    return schemas, executors


def get_available_tools(broker_connected: bool = False) -> tuple[list[dict], dict]:
    """Return only tools that are currently functional.

    When broker is disconnected, excludes tools that need the broker client.
    FMP tools are always available — executors return clear errors if key is missing.
    """
    excluded: set[str] = set()

    if not broker_connected:
        excluded |= BROKER_REQUIRED_TOOLS

    if not excluded:
        return list(ALL_TOOL_SCHEMAS), dict(TOOL_EXECUTORS)

    schemas = [s for s in ALL_TOOL_SCHEMAS if s["name"] not in excluded]
    executors = {k: v for k, v in TOOL_EXECUTORS.items() if k not in excluded}
    return schemas, executors


__all__ = ["ALL_TOOL_SCHEMAS", "TOOL_EXECUTORS", "get_available_tools", "get_tools_for_schedule"]
