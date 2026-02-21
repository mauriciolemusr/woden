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

from backend.ai.tools.auth import AUTH_TOOL_SCHEMAS, AUTH_TOOL_EXECUTORS
from backend.ai.tools.broker import BROKER_TOOL_SCHEMAS, BROKER_TOOL_EXECUTORS
from backend.ai.tools.fmp import FMP_TOOL_SCHEMAS, FMP_TOOL_EXECUTORS
from backend.ai.tools.market import MARKET_TOOL_SCHEMAS, MARKET_TOOL_EXECUTORS
from backend.ai.tools.memory import MEMORY_TOOL_SCHEMAS, MEMORY_TOOL_EXECUTORS
from backend.ai.tools.messaging import MESSAGING_TOOL_SCHEMAS, MESSAGING_TOOL_EXECUTORS
from backend.ai.tools.regime import REGIME_TOOL_SCHEMAS, REGIME_TOOL_EXECUTORS
from backend.ai.tools.scheduling import SCHEDULING_TOOL_SCHEMAS, SCHEDULING_TOOL_EXECUTORS

ALL_TOOL_SCHEMAS: list[dict] = [
    *AUTH_TOOL_SCHEMAS,
    *BROKER_TOOL_SCHEMAS,
    *MARKET_TOOL_SCHEMAS,
    *MEMORY_TOOL_SCHEMAS,
    *MESSAGING_TOOL_SCHEMAS,
    *FMP_TOOL_SCHEMAS,
    *REGIME_TOOL_SCHEMAS,
    *SCHEDULING_TOOL_SCHEMAS,
]

TOOL_EXECUTORS: dict = {
    **AUTH_TOOL_EXECUTORS,
    **BROKER_TOOL_EXECUTORS,
    **MARKET_TOOL_EXECUTORS,
    **MEMORY_TOOL_EXECUTORS,
    **MESSAGING_TOOL_EXECUTORS,
    **FMP_TOOL_EXECUTORS,
    **REGIME_TOOL_EXECUTORS,
    **SCHEDULING_TOOL_EXECUTORS,
}

# Tools that require an authenticated broker connection.
# get_quote and get_technicals depend on the QuoteProvider which needs the
# broker client (E*Trade is the only quote source).
BROKER_REQUIRED_TOOLS = {
    "get_positions", "get_account_balance", "place_order", "place_option_order",
    "get_quote", "get_technicals",
    "get_order_history", "get_transactions", "get_option_chain",
    "get_option_expiry_dates", "lookup_symbol", "cancel_order",
}

# Tool subsets for heartbeat schedule types — reduces input tokens per call.
# None = full set (no filtering).
SCHEDULE_TOOL_SETS: dict[str, set[str] | None] = {
    "position_check": {
        "get_positions", "get_account_balance", "get_quote", "get_technicals",
        "get_company_news", "get_fmp_quote", "place_order", "place_option_order",
        "read_memory", "write_memory", "search_memory", "append_memory",
        "get_regime",
        # v2.1: expanded — technical levels, sector context, macro awareness
        "get_technical_indicators", "get_sector_performance",
        "get_market_news", "get_intraday_prices",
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
        "get_analyst_recommendations", "get_press_releases",
        # v2.2: custom scheduling — EOD may propose prep sessions for tomorrow
        "schedule_heartbeat",
    },
    "memory_tidy": {
        "list_memory_files", "read_memory", "write_memory",
        "append_memory", "delete_memory", "search_memory",
    },
    # morning_scan, watchlist_scan, weekend_research → full set (None = all tools)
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
