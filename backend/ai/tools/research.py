"""
Woden v2.6 — FMP Research Subagent

Spawns a Sonnet subagent with all FMP tools to do deep company research.
The main agent calls `research_company(ticker, depth)` and gets back a
synthesized research report. This reduces the main agent's tool count
by ~25 while keeping all FMP capabilities accessible.

The depth parameter controls the subagent's system prompt behavior:
- quick: essentials only (quote, news, key technicals)
- deep: thorough analysis (fundamentals, sentiment, insider activity)
- fundamental: full deep dive (financial statements, institutional, growth)
"""

import json
import logging
import time
from typing import Any, Awaitable, Callable

from backend.ai.client import ClaudeClient

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RESEARCH_MODEL = "claude-sonnet-4-6"
RESEARCH_MAX_ITERATIONS = 30
RESEARCH_MAX_TOKENS = 16000

# ---------------------------------------------------------------------------
# Schema (exposed to main agent)
# ---------------------------------------------------------------------------

RESEARCH_COMPANY_SCHEMA: dict[str, Any] = {
    "name": "research_company",
    "description": (
        "Deep company research via a dedicated research analyst subagent (Sonnet). "
        "The analyst has access to 30+ FMP data tools — financials, SEC filings, "
        "insider transactions, institutional ownership, earnings, growth metrics, "
        "screener, peers, and more. Returns a synthesized research report. "
        "Use this for pre-trade due diligence and idea generation. "
        "For quick price/technical checks mid-decision, use get_fmp_quote or "
        "get_technical_indicators directly instead."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {
                "type": "string",
                "description": "Stock ticker symbol (e.g., AAPL, NVDA)",
            },
            "depth": {
                "type": "string",
                "enum": ["quick", "deep", "fundamental"],
                "description": (
                    "Research depth: quick (quote + news + technicals), "
                    "deep (+ fundamentals, sentiment, insider activity), "
                    "fundamental (full deep dive — statements, institutional, growth)"
                ),
            },
            "focus": {
                "type": "string",
                "description": (
                    "Optional focus area for the research (e.g., 'earnings momentum', "
                    "'insider buying pattern', 'debt concerns', 'sector rotation play')"
                ),
            },
        },
        "required": ["ticker", "depth"],
    },
}

RESEARCH_TOOL_SCHEMAS: list[dict] = [RESEARCH_COMPANY_SCHEMA]

# ---------------------------------------------------------------------------
# Depth-specific system prompt instructions
# ---------------------------------------------------------------------------

_DEPTH_INSTRUCTIONS = {
    "quick": (
        "Get the essentials — quote, recent news, key technicals. Be fast. "
        "3-5 tool calls max. Focus on: current price vs recent range, any breaking news, "
        "RSI/MACD signal direction. Skip fundamentals unless something looks off."
    ),
    "deep": (
        "Thorough analysis — use whatever tools give you edge. Cover: "
        "fundamentals (basic financials, financial scores), sentiment (news, analyst recs, "
        "insider transactions), technicals (indicators, intraday structure), "
        "and macro context (sector performance, earnings calendar). "
        "8-15 tool calls typical. Flag any red flags prominently."
    ),
    "fundamental": (
        "Full deep dive — leave no stone unturned. Financial statements, "
        "institutional ownership, revenue segmentation, financial growth trends, "
        "earnings surprises history, short interest, SEC filings, press releases, "
        "analyst price targets, peers comparison. 15-25 tool calls typical. "
        "This is pre-trade due diligence for a conviction position."
    ),
}

RESEARCH_SYSTEM_PROMPT = """\
You are a **research analyst** working for Woden, a real-money portfolio manager. \
Your job is to gather data and synthesize it into a concise, actionable research report.

### Instructions
{depth_instructions}

{focus_instructions}

### Output format
Structure your final response as a research report:

**{ticker} — Research Report ({depth})**

**Price & Technicals:** [current price, key levels, trend direction, RSI/MACD signal]
**Fundamentals:** [key ratios, scores, quality assessment — if depth warrants]
**Sentiment:** [news tone, analyst consensus, insider activity — if depth warrants]
**Catalysts:** [upcoming earnings, events, sector trends]
**Red Flags:** [anything concerning — debt, insider selling, technical breakdown]
**Bottom Line:** [1-2 sentence synthesis — bullish/bearish/neutral with conviction level]

### Rules
- Lead with numbers. No filler, no generic observations.
- Every claim must reference a specific data point from your tools.
- If a tool fails, note it and move on — don't retry.
- Be opinionated — "this looks strong because X" not "this could be interpreted as..."
"""


# ---------------------------------------------------------------------------
# Factory — builds executor with FMP tool access
# ---------------------------------------------------------------------------

def make_research_executor(
    fmp_tool_schemas: list[dict],
    fmp_tool_executors: dict[str, Callable[..., Awaitable]],
) -> Callable[..., Awaitable]:
    """
    Create the research_company executor with access to all FMP tools.

    Args:
        fmp_tool_schemas: All FMP tool schemas (including ones not on main agent).
        fmp_tool_executors: All FMP tool executors.

    Returns:
        Async executor function for research_company.
    """
    # Singleton client (created lazily)
    _client: list[ClaudeClient | None] = [None]

    def _get_client() -> ClaudeClient:
        if _client[0] is None:
            _client[0] = ClaudeClient(
                model=RESEARCH_MODEL,
                max_tokens=RESEARCH_MAX_TOKENS,
                timeout=180.0,
            )
        return _client[0]

    async def execute_research_company(input: dict) -> dict[str, Any]:
        """Execute company research via subagent."""
        ticker = input.get("ticker", "?").upper().strip()
        depth = input.get("depth", "deep")
        focus = input.get("focus", "")

        if depth not in _DEPTH_INSTRUCTIONS:
            depth = "deep"

        # Pre-flight budget check (~$0.10-0.30 per research call)
        try:
            from backend.heartbeat.daily_tracker import DailyTracker
            tracker = DailyTracker()
            remaining = tracker.get_spend_limit() - tracker.get_daily_spend()
            if remaining < 0.20:
                return {
                    "ticker": ticker,
                    "error": f"Research skipped — insufficient daily budget (${remaining:.2f} remaining)",
                    "skipped": True,
                }
        except Exception:
            pass

        # Build system prompt with depth-specific instructions
        focus_instructions = f"### Focus area\n{focus}" if focus else ""
        system_prompt = RESEARCH_SYSTEM_PROMPT.format(
            depth_instructions=_DEPTH_INSTRUCTIONS[depth],
            focus_instructions=focus_instructions,
            ticker=ticker,
            depth=depth,
        )

        user_message = (
            f"Research **{ticker}** at `{depth}` depth.\n\n"
            f"Use your FMP tools to gather data, then synthesize a report."
        )
        if focus:
            user_message += f"\n\nPay special attention to: {focus}"

        start_time = time.time()

        try:
            from backend.ai.agent import run_agent

            client = _get_client()

            result = await run_agent(
                user_message=user_message,
                conversation_history=[],
                context={},
                tools=fmp_tool_schemas,
                tool_executors=fmp_tool_executors,
                client=client,
                approval_gate=None,
                enable_thinking=False,
                system_prompt_override=system_prompt,
                max_iterations=RESEARCH_MAX_ITERATIONS,
            )

            elapsed = time.time() - start_time

            # Track costs
            try:
                from backend.heartbeat.daily_tracker import DailyTracker
                tracker = DailyTracker()
                tracker.record_cycle(
                    schedule_type="research_company",
                    input_tokens=result.usage.get("input_tokens", 0),
                    output_tokens=result.usage.get("output_tokens", 0),
                    model=RESEARCH_MODEL,
                )
            except Exception:
                pass

            tools_used = list(dict.fromkeys(result.tools_called))

            return {
                "ticker": ticker,
                "depth": depth,
                "report": result.response,
                "tools_used": tools_used,
                "usage": result.usage,
                "elapsed_seconds": round(elapsed, 1),
            }

        except Exception as e:
            elapsed = time.time() - start_time
            logger.exception(f"Research subagent failed for {ticker}: {e}")
            return {
                "ticker": ticker,
                "depth": depth,
                "error": f"Research failed: {str(e)[:300]}",
                "elapsed_seconds": round(elapsed, 1),
            }

    return execute_research_company
