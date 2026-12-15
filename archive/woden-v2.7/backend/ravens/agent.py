"""
Woden Raven Network — Single Raven Agent

Runs one Raven's tool loop against Ollama Cloud (Qwen3.5-397B).
Each Raven gets its persona as system prompt, a restricted FMP tool set,
and up to RAVEN_MAX_ITERATIONS turns to produce a report.
"""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from backend.ravens.client import OllamaRavenClient, convert_tool_schemas, get_raven_client
from backend.ravens.manager import load_persona, save_report
from backend.ravens.parser import parse_raven_report

logger = logging.getLogger(__name__)

RAVEN_MAX_ITERATIONS = 15

# ---------------------------------------------------------------------------
# Tools Ravens are allowed to use
# ---------------------------------------------------------------------------

# Exact tool names from FMP and Regime tools — read-only public data only.
# Ravens NEVER see: positions, account, memory, broker, conviction, messaging.
RAVEN_ALLOWED_TOOLS: set[str] = {
    # FMP data — full toolset (Phase 1g)
    "get_fmp_quote",
    "get_technical_indicators",
    "get_company_news",
    "get_market_news",
    "get_sector_performance",
    "get_industry_performance",
    "get_basic_financials",
    "get_income_statement",
    "get_financial_scores",
    "get_insider_transactions",
    "scan_watchlist_insiders",
    "get_analyst_recommendations",
    "get_upgrades_downgrades",
    "get_price_target",
    "get_earnings_surprises",
    "get_earnings_calendar",
    "get_institutional_ownership",
    "get_short_interest",
    "get_economic_calendar",
    "get_stock_screener",
    "get_market_movers",
    "get_historical_prices",
    "get_intraday_prices",
    "get_index_quote",
    "get_press_releases",
    "get_ipo_calendar",
    "get_etf_holdings",
    # Phase 1g additions — full FMP for ravens
    "get_company_profile",
    "get_stock_peers",
    "get_revenue_segmentation",
    "get_financial_growth",
    "get_treasury_rates",
    "search_symbol",
    "get_financial_statements",
    "get_dividends_calendar",
    "get_sec_filings",
    "get_company_earnings",
    # Options flow for ravens (Phase 2)
    "get_raven_options_flow",
    # Regime
    "get_regime",
    "batch_regime_scan",
}

# ---------------------------------------------------------------------------
# Shared mission prompt — injected into every Raven's system prompt
# ---------------------------------------------------------------------------

SHARED_MISSION_PROMPT = """\
You are a financial intelligence Raven in Woden's scanning network. \
You hunt for actionable trade ideas using your data tools.

RULES:
- Use your tools to gather data BEFORE writing your report.
- Do NOT echo raw tool output as your report.
- Quality over quantity: 3 strong flags beat 10 weak ones.
- Your FINAL message must be ONLY a JSON object. No prose before or after.

CRITICAL: Your final JSON must use EXACTLY these keys:
- "raven": your name (string)
- "mandate": one-line description of your scan (string)
- "flagged": array of objects, each with keys "ticker" (string), "reason" (string), "conviction" (float 0.0-1.0)
- "screened_count": how many tickers you evaluated (integer)
- "top_ideas": array of objects with "ticker", "thesis", "entry", "stop", "target"
- "macro_notes": market context observations (string)
- "risk_flags": array of risk warning strings
- "summary": 2-3 sentence overview of your scan (string)

Conviction scale: 0.5=interesting, 0.7=compelling, 0.9=high conviction. Only flag tickers with conviction >= 0.6.

RAVEN SCOPE: Your job is the SETUP — identify the opportunity, the strike/level, the thesis, the conviction.
DO NOT suggest position size, dollar amounts, or number of contracts. That is Woden's decision.

Example: {"raven":"huginn","mandate":"Tech momentum","flagged":[{"ticker":"NVDA","reason":"breakout above 200-SMA on volume","conviction":0.8}],"screened_count":25,"top_ideas":[],"macro_notes":"SPY holding above 50-SMA","risk_flags":[],"summary":"Scanned 25 tech names, NVDA showing strongest setup."}
"""

# ---------------------------------------------------------------------------
# Main Raven execution
# ---------------------------------------------------------------------------

async def run_raven(
    name: str,
    task_override: str | None = None,
    tool_schemas: list[dict[str, Any]] | None = None,
    tool_executors: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Execute a single Raven's scanning loop.

    Args:
        name: Raven name (e.g., "huginn").
        task_override: Optional custom task instruction (overrides persona mandate).
        tool_schemas: Anthropic-format tool schemas to use (loaded from registry if None).
        tool_executors: Tool executor dict (loaded from registry if None).

    Returns:
        RavenReport dict with standardized fields.
    """
    start_time = time.time()
    logger.info(f"Raven {name}: starting scan")

    # Load persona
    persona_content = load_persona(name)
    if not persona_content:
        return _error_report(name, "Persona not found", start_time)

    # Load tool registry if not provided
    if tool_schemas is None or tool_executors is None:
        try:
            from backend.ai.tools.fmp import FMP_TOOL_SCHEMAS, FMP_TOOL_EXECUTORS
            from backend.ai.tools.regime import REGIME_TOOL_SCHEMAS, REGIME_TOOL_EXECUTORS
            all_schemas = [*FMP_TOOL_SCHEMAS, *REGIME_TOOL_SCHEMAS]
            all_executors = {**FMP_TOOL_EXECUTORS, **REGIME_TOOL_EXECUTORS}
        except ImportError as e:
            logger.error(f"Raven {name}: failed to import tools: {e}")
            return _error_report(name, f"Tool import failed: {e}", start_time)
    else:
        all_schemas = tool_schemas
        all_executors = tool_executors

    # Filter to allowed tools only
    raven_schemas = [s for s in all_schemas if s["name"] in RAVEN_ALLOWED_TOOLS]
    raven_executors = {k: v for k, v in all_executors.items() if k in RAVEN_ALLOWED_TOOLS}

    # Convert to OpenAI format
    openai_tools = convert_tool_schemas(raven_schemas)

    # C1: Build Woden context snapshot for raven awareness
    woden_context = _build_raven_context()

    # C2: Load per-raven history
    from backend.ravens.memory import load_raven_history
    raven_history = load_raven_history(name)

    # Build system prompt with context injection
    context_parts = [SHARED_MISSION_PROMPT]
    if woden_context:
        context_parts.append(f"---\nWODEN'S CURRENT STATE (read-only context):\n{woden_context}\n---")
    if raven_history:
        context_parts.append(raven_history)
    context_parts.append(f"---\n\n{persona_content}")
    system_prompt = "\n\n".join(context_parts)

    # Build initial user message
    if task_override:
        user_task = (
            f"Special task override:\n{task_override}\n\n"
            f"Run your scan using your tools and produce the JSON report."
        )
    else:
        user_task = (
            f"Run your {name} scan now. Use your screener parameters as a guide. "
            f"Gather data with your tools. End with the JSON report."
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_task},
    ]

    client = get_raven_client()
    iterations = 0
    final_response = ""

    # Tool loop
    while iterations < RAVEN_MAX_ITERATIONS:
        iterations += 1

        try:
            response = await client.chat(
                messages=messages,
                tools=openai_tools if openai_tools else None,
                max_tokens=4096,
                temperature=0.2,
            )
        except Exception as e:
            logger.error(f"Raven {name} Ollama call failed on iter {iterations}: {e}")
            return _error_report(name, f"Ollama call failed: {str(e)[:200]}", start_time)

        # If model returned tool calls, execute them
        if response.tool_calls:
            # Add assistant message with tool calls
            tool_calls_payload = [
                {
                    "id": f"call_{i}",
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                }
                for i, tc in enumerate(response.tool_calls)
            ]
            messages.append({
                "role": "assistant",
                "content": response.content or None,
                "tool_calls": tool_calls_payload,
            })

            # Execute each tool call
            for i, tc in enumerate(response.tool_calls):
                tool_result = await _execute_raven_tool(
                    tc.name, tc.arguments, raven_executors
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": f"call_{i}",
                    "content": json.dumps(tool_result, default=str)[:12000],
                })

            continue  # Next iteration

        # No tool calls — this is the final response
        final_response = response.content or ""

        # Mid-loop nudge: if too few unique tools, push for more data gathering
        tools_used = set()
        for m in messages:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    tools_used.add(tc["function"]["name"])
        total_unique_tools = len(tools_used)
        if iterations >= 2 and total_unique_tools < 3 and openai_tools:
            logger.info(f"Raven {name}: only {total_unique_tools} unique tools after {iterations} iters, nudging")
            messages.append({"role": "assistant", "content": final_response})
            messages.append({
                "role": "user",
                "content": (
                    f"You've only used {total_unique_tools} unique tools so far. Use more tools to "
                    f"gather data before writing your report. Call at least 3-4 different "
                    f"data tools (quotes, technicals, news, financials) then produce the report."
                ),
            })
            continue

        # If model returned JSON without calling tools and we have no data yet,
        # inject correction to prompt tool use first
        if iterations == 1 and not final_response.strip().startswith("{"):
            # First turn should use tools before reporting
            if openai_tools:
                messages.append({"role": "assistant", "content": final_response})
                messages.append({
                    "role": "user",
                    "content": (
                        "You haven't gathered any data yet. Please use your tools "
                        "to scan the market before producing your report."
                    ),
                })
                continue

        # Got final response
        break

    if not final_response:
        final_response = messages[-1].get("content", "") if messages else ""

    # Post-loop nudge: if final response looks like raw tool output (no report keys), ask for the report
    from backend.ravens.parser import _REPORT_KEYS
    if final_response and iterations < RAVEN_MAX_ITERATIONS:
        # Check if it looks like raw tool output or missing JSON
        # Compute unique tools used across the entire run
        _post_tools_used = set()
        for m in messages:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    _post_tools_used.add(tc["function"]["name"])
        _post_unique_tools = len(_post_tools_used)

        _needs_nudge = "{" not in final_response

        # Also nudge if very few unique tools were used (raven barely scanned)
        if not _needs_nudge and _post_unique_tools < 3:
            _needs_nudge = True
            logger.info(f"Raven {name}: only {_post_unique_tools} unique tools used, nudging for proper scan")
        if not _needs_nudge and "{" in final_response:
            # Has JSON but may be echoed tool output — check for report keys
            try:
                import re as _re
                _json_match = _re.search(r'\{.*\}', final_response, _re.DOTALL)
                if _json_match:
                    _parsed_check = json.loads(_json_match.group())
                    if isinstance(_parsed_check, dict) and not (set(_parsed_check.keys()) & _REPORT_KEYS):
                        _needs_nudge = True
                        logger.info(f"Raven {name}: final response looks like raw tool output, nudging")
            except (json.JSONDecodeError, ValueError):
                pass

        if _needs_nudge:
            logger.info(f"Raven {name}: no JSON in final response, nudging for report")
            messages.append({"role": "assistant", "content": final_response})
            messages.append({
                "role": "user",
                "content": (
                    "You have finished gathering data. Now produce your final report as a JSON object. "
                    "Include these keys: raven, mandate, flagged (array of {ticker, reason, conviction}), "
                    "screened_count, top_ideas, macro_notes, risk_flags, summary. "
                    "Write thorough analysis in the reason/summary fields."
                ),
            })
            try:
                response = await client.chat(
                    messages=messages,
                    tools=None,  # No tools — just produce the report
                    max_tokens=4096,
                    temperature=0.2,
                )
                final_response = response.content or final_response
            except Exception as e:
                logger.warning(f"Raven {name}: nudge call failed: {e}")

    # Parse the report
    report = parse_raven_report(final_response, raven_name=name)

    # Add metadata
    elapsed = time.time() - start_time
    report["elapsed_seconds"] = round(elapsed, 1)
    report["iterations"] = iterations
    report["timestamp"] = datetime.now(timezone.utc).isoformat()
    report["task_override"] = task_override

    # Save report to disk
    save_report(name, report)

    # C2 + C3: Save raven history and update stats
    try:
        from backend.ravens.memory import save_raven_history, update_raven_stats
        save_raven_history(name, report)
        update_raven_stats(name, report)
    except Exception as e:
        logger.debug(f"Raven memory update failed for {name}: {e}")

    flagged_count = len(report.get("flagged", []))
    logger.info(
        f"Raven {name}: done in {elapsed:.1f}s, {iterations} iters, "
        f"{flagged_count} flagged, screened={report.get('screened_count', 0)}"
    )

    return report


# ---------------------------------------------------------------------------
# Tool executor for Ravens
# ---------------------------------------------------------------------------

async def _execute_raven_tool(
    name: str,
    arguments: dict[str, Any],
    executors: dict[str, Any],
) -> Any:
    """Execute a tool call for a Raven. Returns error dict on failure."""
    executor = executors.get(name)
    if not executor:
        return {"error": f"Tool '{name}' not available to Ravens"}
    try:
        result = await executor(arguments)
        return result
    except Exception as e:
        logger.debug(f"Raven tool {name} failed: {e}")
        return {"error": str(e)[:200]}


# ---------------------------------------------------------------------------
# Error report helper
# ---------------------------------------------------------------------------

def _build_raven_context() -> str:
    """
    C1: Build a ~500 token context block from Woden's state for Raven awareness.

    Includes: current positions, conviction pipeline, dismissed tickers,
    strategy summary, track record snapshot.
    """
    from pathlib import Path
    parts: list[str] = []
    data_dir = Path(__file__).parent.parent.parent / "data"
    memory_dir = data_dir / "woden_memory"

    # Current positions from last_snapshot.json
    try:
        snapshot_path = data_dir / "last_snapshot.json"
        if snapshot_path.exists():
            snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
            prices = snap.get("prices", {})
            if prices:
                pos_strs = [f"{t} (${p:.0f})" for t, p in list(prices.items())[:8]]
                parts.append(f"POSITIONS: {', '.join(pos_strs)}")
    except Exception:
        pass

    # Conviction pipeline
    try:
        pipeline_path = data_dir / "conviction_pipeline.json"
        if pipeline_path.exists():
            items = json.loads(pipeline_path.read_text(encoding="utf-8"))
            if isinstance(items, dict):
                items = items.get("items", [])
            if items:
                pipe_strs = [f"{i['ticker']} ({i.get('stage', '?')})" for i in items[:8]]
                parts.append(f"PIPELINE: {', '.join(pipe_strs)}")
    except Exception:
        pass

    # Dismissed tickers
    try:
        dismissed_path = data_dir / "ravens" / "dismissed.json"
        if dismissed_path.exists():
            dismissed = json.loads(dismissed_path.read_text(encoding="utf-8"))
            if dismissed:
                tickers = [d["ticker"] for d in dismissed[-10:]]
                parts.append(f"DISMISSED (do NOT re-flag): {', '.join(tickers)}")
    except Exception:
        pass

    # Strategy summary (first 3 non-header lines)
    try:
        strat_path = memory_dir / "strategy.md"
        if strat_path.exists():
            lines = strat_path.read_text(encoding="utf-8").splitlines()
            content_lines = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")][:3]
            if content_lines:
                parts.append(f"STRATEGY: {' '.join(content_lines)[:200]}")
    except Exception:
        pass

    # Track record header
    try:
        tr_path = memory_dir / "track_record.md"
        if tr_path.exists():
            content = tr_path.read_text(encoding="utf-8")
            # Extract aggregate stats section
            import re
            stats_match = re.search(r'## Aggregate Stats\n((?:- .+\n)*)', content)
            if stats_match:
                stats = stats_match.group(1).strip()[:200]
                parts.append(f"TRACK RECORD: {stats}")
    except Exception:
        pass

    return "\n".join(parts)


def _error_report(name: str, reason: str, start_time: float) -> dict[str, Any]:
    """Return a standardized error report."""
    return {
        "raven": name,
        "mandate": "",
        "flagged": [],
        "screened_count": 0,
        "top_ideas": [],
        "macro_notes": "",
        "risk_flags": [],
        "summary": f"Scan failed: {reason}",
        "error": True,
        "error_reason": reason,
        "elapsed_seconds": round(time.time() - start_time, 1),
        "iterations": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
