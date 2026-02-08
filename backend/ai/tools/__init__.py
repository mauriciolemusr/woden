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

from backend.ai.tools.broker import BROKER_TOOL_SCHEMAS, BROKER_TOOL_EXECUTORS
from backend.ai.tools.market import MARKET_TOOL_SCHEMAS, MARKET_TOOL_EXECUTORS
from backend.ai.tools.memory import MEMORY_TOOL_SCHEMAS, MEMORY_TOOL_EXECUTORS

ALL_TOOL_SCHEMAS: list[dict] = [
    *BROKER_TOOL_SCHEMAS,
    *MARKET_TOOL_SCHEMAS,
    *MEMORY_TOOL_SCHEMAS,
]

TOOL_EXECUTORS: dict = {
    **BROKER_TOOL_EXECUTORS,
    **MARKET_TOOL_EXECUTORS,
    **MEMORY_TOOL_EXECUTORS,
}

__all__ = ["ALL_TOOL_SCHEMAS", "TOOL_EXECUTORS"]
