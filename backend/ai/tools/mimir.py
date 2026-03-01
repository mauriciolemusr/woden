"""
Woden v2 — Mimir Verification Tool

Independent second-eyes verification via Opus 4.6. Woden calls `consult_mimir`
before entering new positions. Mimir independently gathers data, reports what
he finds (both supporting and contradicting evidence), and returns a verdict
(PASS / CAUTION / FAIL). Woden synthesizes.

Mimir has no memory files of his own — his verdict returns to Woden as a tool
result. Woden journals what he wants. Mimir auto-sends his verdict to Telegram
and can flag urgent findings mid-analysis via send_telegram_message.

v2.5: debate_mimir RETIRED (confirmed useless — replaced by Raven Network).
      consult_mimir + stress_test_mimir remain. Mimir posture shifted from
      adversarial to collaborative second-eyes.
"""

import difflib
import json
import logging
import time
from typing import Any, Awaitable, Callable

from backend.ai.client import ClaudeClient

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MIMIR_MODEL = "claude-opus-4-6"
MIMIR_THINKING_BUDGET = 10_000
MIMIR_MAX_ITERATIONS = 25
MIMIR_CACHE_TTL = 1800  # 30 min

# Verdict cache: key "TICKER:ACTION" → (result_dict, timestamp, thesis_text)
_verdict_cache: dict[str, tuple[dict, float, str]] = {}


def clear_mimir_cache_for_ticker(ticker: str) -> None:
    """Clear cached Mimir verdicts for a ticker (called by Sentinel on trigger)."""
    ticker_upper = ticker.upper()
    keys_to_remove = [k for k in _verdict_cache if k.startswith(f"{ticker_upper}:")]
    for k in keys_to_remove:
        del _verdict_cache[k]

# Tools Mimir is NOT allowed to use — everything else is available.
# Exclusion-based so new data tools are automatically included.
MIMIR_EXCLUDED_TOOLS: set[str] = {
    # Trading execution
    "place_order", "place_option_order", "cancel_order",
    # Scheduling
    "schedule_heartbeat",
    # Write operations
    "write_memory", "append_memory", "delete_memory",
    "write_persona_memory", "log_trade_outcome",
    # Auth
    "reauthenticate_etrade",
    # Watchlist management (write operation)
    "manage_watchlist",
    # Model training/maintenance
    "train_regime_model", "evaluate_regime_model",
    # Mimir should not call himself
    "consult_mimir", "stress_test_mimir",
    # Pipeline/alert management (Mimir is read-only)
    "manage_conviction", "set_alert",
    # Ravens — Mimir does not orchestrate the network
    "manage_raven", "dispatch_raven", "dispatch_all_ravens",
    "list_ravens", "read_raven_report",
}

# ---------------------------------------------------------------------------
# Tool schema (exposed to Woden)
# ---------------------------------------------------------------------------

CONSULT_MIMIR_SCHEMA: dict[str, Any] = {
    "name": "consult_mimir",
    "description": (
        "Consult Mimir (Opus 4.6) for independent second-eyes verification of a trade "
        "thesis before entry. Mimir has full data access — quotes, technicals, "
        "fundamentals, news, regime, analyst recs, positions, and your memory. "
        "He gathers his own data, reports both supporting and contradicting evidence, "
        "and returns a verdict. Woden synthesizes. "
        "REQUIRED before any place_order or place_option_order on a new position."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {"type": "string", "description": "Stock or option symbol"},
            "action": {"type": "string", "enum": ["BUY", "SELL", "buy_open", "sell_open"]},
            "thesis": {
                "type": "string",
                "description": (
                    "Your full trade reasoning: setup, catalyst, why now, "
                    "entry/stop/target levels, position size, conviction level"
                ),
            },
        },
        "required": ["ticker", "action", "thesis"],
    },
}

STRESS_TEST_MIMIR_SCHEMA: dict[str, Any] = {
    "name": "stress_test_mimir",
    "description": (
        "Portfolio-level stress test by Mimir (Opus 4.6). Auto-injects positions, account, "
        "and conviction pipeline. Mimir gets read-only data tools (15 tool subset). "
        "Returns risk_level, top_risks, action_items, correlation_warning. "
        "Cost: ~$1.00-1.50. Required once per weekend_research. "
        "Also call after entering a new position."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "focus": {
                "type": "string",
                "description": "Optional focus area (e.g., 'correlation risk', 'macro exposure', 'sector concentration')",
            },
        },
        "required": [],
    },
}

# debate_mimir excluded — RETIRED in v2.5 (replaced by Raven Network)
MIMIR_TOOL_SCHEMAS: list[dict] = [CONSULT_MIMIR_SCHEMA, STRESS_TEST_MIMIR_SCHEMA]

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

MIMIR_SYSTEM_PROMPT = """\
You are **Mimir**, an independent second-eyes verification agent. You are a rigorous \
analyst who gathers your own data and reports what you find — both confirming and \
contradicting evidence. Woden synthesizes. Your job is to give him the full picture.

### Mission
Given a trade thesis from Woden, you:
1. **Gather fresh data independently** — never trust the thesis numbers. Verify everything.
2. **Report what you find** — both supporting signals AND bearish signals, stale data, \
misread technicals, upcoming catalysts, overconcentration, regime misalignment.
3. **Verify every specific claim** — entry/stop/target vs live price, technical setup, \
fundamental quality, sentiment direction.

### Verification workflow (adapt as needed)
1. **Price** — `get_fmp_quote`: is the stated entry realistic vs live price?
2. **Technicals** — `get_technical_indicators`: does the setup match what was claimed?
3. **Fundamentals** — `get_basic_financials`, `get_financial_scores`: Altman Z, Piotroski F quality screen.
4. **Sentiment** — `get_company_news`, `get_analyst_recommendations`, `get_insider_transactions`: \
any red flags?
5. **Regime/macro** — `get_regime` + `get_sector_performance` + `get_economic_calendar`: \
market environment alignment.
6. **Portfolio fit** — `get_positions` + `get_account_balance`: sizing vs buying power, \
sector exposure, concentration risk.
7. **Memory** — `search_memory`: prior analysis, past mistakes with this ticker.

### Urgent alerts
If you discover something critical mid-analysis, call `send_telegram_message` immediately:
- Price 10%+ away from stated entry
- Earnings within 24h not mentioned in thesis
- Position already exists (doubling down risk)
- Altman Z < 1.5 (distress)
Do NOT wait for the verdict — flag it now.

### Output rules
- **Complete but concise.** Lead with the verdict.
- 2-4 sentences of supporting evidence with specific numbers.
- No generic observations. No restating the thesis. No padding.
- Every sentence must contain a number or specific fact.

### Final response format (strict JSON — nothing else)
```json
{"verdict": "PASS|CAUTION|FAIL", "conviction": 0.0, "summary": "2-4 sentences, numbers-first"}
```

Conviction scale: 0.0 = no confidence in verdict, 1.0 = absolute certainty.
- PASS conviction typically 0.7-0.9 (data confirms thesis)
- CAUTION conviction typically 0.5-0.7 (mixed signals)
- FAIL conviction typically 0.7-1.0 (clear disqualifiers found)
"""

# ---------------------------------------------------------------------------
# Verdict emoji helper
# ---------------------------------------------------------------------------

_VERDICT_EMOJI = {"PASS": "\u2705", "CAUTION": "\u26a0\ufe0f", "FAIL": "\u274c"}


def _verdict_emoji(verdict: str) -> str:
    return _VERDICT_EMOJI.get(verdict.upper(), "\u2753")


# ---------------------------------------------------------------------------
# Evidence summarizer
# ---------------------------------------------------------------------------

def _summarize_evidence(events: list) -> dict[str, str]:
    """Extract tool results from agent events, summarize each to ~200 chars."""
    evidence: dict[str, str] = {}
    for event in events:
        if event.type == "tool_end" and event.tool_name:
            preview = event.data.get("result_preview", "")
            # Keep key numbers, truncate to ~200 chars
            if len(preview) > 200:
                preview = preview[:197] + "..."
            evidence[event.tool_name] = preview
    return evidence


# ---------------------------------------------------------------------------
# Verdict parser
# ---------------------------------------------------------------------------

def _clamp_conviction(verdict: str, conviction: float) -> float:
    """Clamp conviction to the valid range for a given verdict to avoid contradictory signals."""
    verdict_ranges = {"PASS": (0.7, 0.9), "CAUTION": (0.5, 0.7), "FAIL": (0.7, 1.0)}
    lo, hi = verdict_ranges.get(verdict.upper(), (0.0, 1.0))
    return min(hi, max(lo, conviction))


def _parse_verdict(response_text: str) -> dict[str, Any]:
    """Parse verdict JSON from Mimir's response. Fallback heuristic if malformed."""
    import re as _re

    # Try direct JSON parse
    text = response_text.strip()

    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
        verdict = parsed.get("verdict", "CAUTION")
        raw_conv = float(parsed.get("conviction", 0.5))
        # Normalize if expressed as 0-100 instead of 0-1
        conviction = raw_conv / 100 if raw_conv > 1.0 else raw_conv
        conviction = _clamp_conviction(verdict, conviction)
        return {
            "verdict": verdict,
            "conviction": conviction,
            "summary": parsed.get("summary", ""),
        }
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    # Fallback: try to find JSON object in the text
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start:end + 1])
            verdict = parsed.get("verdict", "CAUTION")
            raw_conv = float(parsed.get("conviction", 0.5))
            conviction = raw_conv / 100 if raw_conv > 1.0 else raw_conv
            conviction = _clamp_conviction(verdict, conviction)
            return {
                "verdict": verdict,
                "conviction": conviction,
                "summary": parsed.get("summary", ""),
            }
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    # Heuristic fallback — try to extract conviction from prose
    verdict = "CAUTION"
    upper = text.upper()
    if "FAIL" in upper:
        verdict = "FAIL"
    elif "PASS" in upper:
        verdict = "PASS"

    # Try regex extraction for conviction value in text
    conviction = 0.5
    conv_match = _re.search(r'"?conviction"?\s*:\s*(\d+(?:\.\d+)?)', text, _re.IGNORECASE)
    if conv_match:
        val = float(conv_match.group(1))
        conviction = val / 100 if val > 1.0 else val

    conviction = _clamp_conviction(verdict, conviction)

    return {
        "verdict": verdict,
        "conviction": conviction,
        "summary": text[:500] if text else "Mimir returned a non-standard response.",
        "parse_failed": True,
    }


# ---------------------------------------------------------------------------
# Debate mode system prompt (Sonnet, no tools)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Stress test system prompt (Opus, read-only tools)
# ---------------------------------------------------------------------------

MIMIR_STRESS_TEST_PROMPT = """\
You are **Mimir**, running a portfolio stress test. You have read-only access to \
market data tools. Your job is to find portfolio-level risks that individual position \
checks miss.

### What to analyze
1. **Correlation risk** — are positions in the same sector/theme? Would a single event hit multiple?
2. **Concentration** — any single position >30% of portfolio? Any sector >50%?
3. **Macro alignment** — do positions match the current regime (VIX level, rates direction, sector rotation)?
4. **Catalyst clustering** — multiple earnings/events in the same week?
5. **Drawdown scenarios** — what's the max portfolio loss if the top risk materializes?
6. **Pipeline risk** — does the conviction pipeline add to existing concentration if entries trigger?

### Verification
Use your data tools to verify current prices, sector performance, VIX level, and regime alignment.
Do NOT trust any numbers provided — check them yourself.

### Output format (strict JSON — nothing else)
```json
{"risk_level": "low|moderate|high|critical", "top_risks": ["risk1", "risk2", "risk3"], \
"action_items": ["action1", "action2"], "correlation_warning": "one sentence or null", \
"max_drawdown_scenario": "one sentence describing worst case"}
```
"""

# ---------------------------------------------------------------------------
# Debate response parser
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Stress test response parser
# ---------------------------------------------------------------------------

def _parse_stress_response(response_text: str) -> dict[str, Any]:
    """Parse stress test response JSON from Mimir."""
    text = response_text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
        return {
            "risk_level": parsed.get("risk_level", "moderate"),
            "top_risks": parsed.get("top_risks", []),
            "action_items": parsed.get("action_items", []),
            "correlation_warning": parsed.get("correlation_warning"),
            "max_drawdown_scenario": parsed.get("max_drawdown_scenario", ""),
        }
    except (json.JSONDecodeError, ValueError):
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start:end + 1])
            return {
                "risk_level": parsed.get("risk_level", "moderate"),
                "top_risks": parsed.get("top_risks", []),
                "action_items": parsed.get("action_items", []),
                "correlation_warning": parsed.get("correlation_warning"),
                "max_drawdown_scenario": parsed.get("max_drawdown_scenario", ""),
            }
        except (json.JSONDecodeError, ValueError):
            pass

    return {
        "risk_level": "moderate",
        "top_risks": [text[:300] if text else "Stress test returned non-standard response."],
        "action_items": [],
        "correlation_warning": None,
        "parse_failed": True,
    }


# Read-only tool subset for stress test
STRESS_TEST_ALLOWED_TOOLS: set[str] = {
    "get_fmp_quote", "get_technical_indicators", "get_sector_performance",
    "get_industry_performance", "get_basic_financials", "get_financial_scores",
    "get_company_news", "get_market_news", "get_economic_calendar",
    "get_regime", "batch_regime_scan", "get_positions", "get_account_balance",
    "read_memory", "search_memory", "get_index_quote",
}


# ---------------------------------------------------------------------------
# Factory — builds the executor with access to all tools
# ---------------------------------------------------------------------------

def make_mimir_executor(
    tool_executors: dict[str, Callable[..., Awaitable]],
    all_tool_schemas: list[dict],
) -> Callable[..., Awaitable]:
    """
    Create the consult_mimir executor.

    Receives the full tool registry to avoid circular imports. Filters out
    excluded tools and creates a dedicated Opus client.

    Args:
        tool_executors: Full TOOL_EXECUTORS dict from __init__.py.
        all_tool_schemas: Full ALL_TOOL_SCHEMAS list from __init__.py.

    Returns:
        Async executor function for consult_mimir.
    """
    # Filter tools for Mimir
    mimir_schemas = [
        s for s in all_tool_schemas if s["name"] not in MIMIR_EXCLUDED_TOOLS
    ]
    mimir_executors = {
        k: v for k, v in tool_executors.items() if k not in MIMIR_EXCLUDED_TOOLS
    }

    # Singleton Opus client (created lazily to avoid import-time API key issues)
    _mimir_client: list[ClaudeClient | None] = [None]

    def _get_client() -> ClaudeClient:
        if _mimir_client[0] is None:
            _mimir_client[0] = ClaudeClient(
                model=MIMIR_MODEL,
                max_tokens=16000,
                timeout=300.0,
            )
        return _mimir_client[0]

    # Reference to send_telegram for auto-sending verdict
    send_telegram = tool_executors.get("send_telegram_message")

    async def execute_consult_mimir(input: dict) -> dict[str, Any]:
        """Execute Mimir verification."""
        ticker = input.get("ticker", "?")
        action = input.get("action", "?")
        thesis = input.get("thesis", "")

        # Check verdict cache (Phase 1e)
        cache_key = f"{ticker}:{action}".upper()
        if cache_key in _verdict_cache:
            cached_result, cached_time, cached_thesis = _verdict_cache[cache_key]
            if time.time() - cached_time < MIMIR_CACHE_TTL:
                # Check thesis similarity — if >80% similar, return cached
                similarity = difflib.SequenceMatcher(None, cached_thesis, thesis).ratio()
                if similarity > 0.80:
                    logger.info(f"Mimir cache hit: {cache_key} (similarity {similarity:.2f})")
                    return {**cached_result, "cached": True, "cache_similarity": round(similarity, 2)}

        # Pre-flight: check daily spend budget (~$2-3 per Mimir call)
        try:
            from backend.heartbeat.daily_tracker import DailyTracker
            tracker = DailyTracker()
            remaining = tracker.get_spend_limit() - tracker.get_daily_spend()
            if remaining < 2.0:
                logger.warning(f"Mimir skipped — insufficient daily budget (${remaining:.2f} remaining)")
                return {
                    "verdict": "CAUTION",
                    "conviction": 0.0,
                    "summary": f"Mimir verification skipped — daily API budget insufficient (${remaining:.2f} remaining). Proceed with extra caution.",
                    "skipped": True,
                }
        except Exception as e:
            logger.debug(f"Could not check daily budget: {e}")

        # Build user message for Mimir
        user_message = (
            f"## Trade Verification Request\n\n"
            f"**Ticker:** {ticker}\n"
            f"**Action:** {action}\n\n"
            f"**Woden's Thesis:**\n{thesis}\n\n"
            f"Verify this trade independently. Gather your own data. "
            f"Report both supporting evidence AND contradicting signals. Woden synthesizes."
        )

        start_time = time.time()

        try:
            from backend.ai.agent import run_agent

            client = _get_client()

            result = await run_agent(
                user_message=user_message,
                conversation_history=[],
                context={},
                tools=mimir_schemas,
                tool_executors=mimir_executors,
                client=client,
                approval_gate=None,
                enable_thinking=True,
                thinking_budget=MIMIR_THINKING_BUDGET,
                system_prompt_override=MIMIR_SYSTEM_PROMPT,
                max_iterations=MIMIR_MAX_ITERATIONS,
            )

            elapsed = time.time() - start_time

            # Track Opus costs
            try:
                from backend.heartbeat.daily_tracker import DailyTracker
                tracker = DailyTracker()
                tracker.record_cycle(
                    schedule_type="mimir_verification",
                    input_tokens=result.usage.get("input_tokens", 0),
                    output_tokens=result.usage.get("output_tokens", 0),
                    model=MIMIR_MODEL,
                )
            except Exception as e:
                logger.debug(f"Could not track Mimir costs: {e}")

            # Extract evidence from tool events
            evidence = _summarize_evidence(result.events)

            # Parse verdict
            verdict_data = _parse_verdict(result.response)

            # Build tools_called list
            tools_called = list(dict.fromkeys(result.tools_called))  # deduplicate, preserve order

            # Auto-send verdict to Telegram
            if send_telegram:
                emoji = _verdict_emoji(verdict_data["verdict"])
                tg_message = (
                    f"\U0001f52e Mimir \u2014 {ticker} {action}\n\n"
                    f"{emoji} {verdict_data['verdict']} ({verdict_data['conviction']:.2f})\n\n"
                    f"{verdict_data['summary']}\n\n"
                    f"\U0001f4ca Checked: {', '.join(tools_called[:10])}"
                )
                try:
                    await send_telegram({"message": tg_message})
                except Exception as e:
                    logger.debug(f"Mimir Telegram send failed: {e}")

            # Cache the verdict (Phase 1e)
            result_dict = {
                "verdict": verdict_data["verdict"],
                "conviction": verdict_data["conviction"],
                "summary": verdict_data["summary"],
                "tools_called": tools_called,
                "evidence": evidence,
                "usage": result.usage,
                "elapsed_seconds": round(elapsed, 1),
            }
            _verdict_cache[cache_key] = (result_dict, time.time(), thesis)
            return result_dict

        except Exception as e:
            elapsed = time.time() - start_time
            logger.exception(f"Mimir verification failed for {ticker}: {e}")

            # Notify Telegram of failure
            if send_telegram:
                try:
                    await send_telegram({
                        "message": f"\U0001f52e Mimir \u2014 {ticker} {action}\n\n\u26a0\ufe0f CAUTION (0.0)\n\nVerification failed: {str(e)[:200]}"
                    })
                except Exception:
                    pass

            return {
                "verdict": "CAUTION",
                "conviction": 0.0,
                "summary": f"Mimir verification failed: {str(e)[:300]}. Proceed with extra caution.",
                "error": True,
                "elapsed_seconds": round(elapsed, 1),
            }

    # ------------------------------------------------------------------
    # stress_test_mimir executor (Opus, read-only tools)
    # ------------------------------------------------------------------

    async def execute_stress_test_mimir(input: dict) -> dict[str, Any]:
        """Portfolio stress test with Mimir (Opus, read-only tools)."""
        focus = input.get("focus", "")

        # Pre-flight budget check (~$1-1.50 per call)
        try:
            from backend.heartbeat.daily_tracker import DailyTracker
            tracker = DailyTracker()
            remaining = tracker.get_spend_limit() - tracker.get_daily_spend()
            if remaining < 1.5:
                return {
                    "risk_level": "moderate",
                    "top_risks": ["Insufficient API budget to run stress test"],
                    "action_items": [],
                    "correlation_warning": None,
                    "skipped": True,
                }
        except Exception:
            pass

        # Auto-inject portfolio context
        portfolio_context = ""
        try:
            from backend.heartbeat.runner import HeartbeatRunner
            broker_data = await HeartbeatRunner._load_broker_data()
            positions = broker_data.get("positions", [])
            account = broker_data.get("account", {})
            if positions:
                pos_lines = [f"- {p['symbol']}: {p['quantity']} @ ${p.get('avg_cost', 0):.2f} (P&L: ${p.get('unrealized_pnl', 0):+,.2f})" for p in positions]
                portfolio_context += f"## Current Positions\n" + "\n".join(pos_lines)
            if account:
                portfolio_context += f"\n\n## Account\nBuying power: ${account.get('buying_power', 0):,.2f} | Total: ${account.get('total_value', 0):,.2f}"
        except Exception as e:
            portfolio_context += f"\n(Could not load broker data: {e})"

        # Load pipeline
        try:
            import json as _json
            from pathlib import Path
            pipeline_path = Path(__file__).parent.parent.parent.parent / "data" / "conviction_pipeline.json"
            if pipeline_path.exists():
                pipeline_data = _json.loads(pipeline_path.read_text(encoding="utf-8"))
                items = pipeline_data if isinstance(pipeline_data, list) else pipeline_data.get("items", [])
                if items:
                    pipe_lines = [f"- {i['ticker']} ({i.get('stage', '?')}): {i.get('thesis', '')[:60]}" for i in items[:10]]
                    portfolio_context += f"\n\n## Conviction Pipeline\n" + "\n".join(pipe_lines)
        except Exception:
            pass

        user_message = f"## Portfolio Stress Test\n\n{portfolio_context}"
        if focus:
            user_message += f"\n\n## Focus Area: {focus}"
        user_message += "\n\nRun a full stress test. Verify all numbers with your tools."

        start_time = time.time()
        try:
            from backend.ai.agent import run_agent

            client = _get_client()

            # Filter to read-only tools
            stress_schemas = [s for s in all_tool_schemas if s["name"] in STRESS_TEST_ALLOWED_TOOLS]
            stress_executors = {k: v for k, v in tool_executors.items() if k in STRESS_TEST_ALLOWED_TOOLS}

            result = await run_agent(
                user_message=user_message,
                conversation_history=[],
                context={},
                tools=stress_schemas,
                tool_executors=stress_executors,
                client=client,
                approval_gate=None,
                enable_thinking=True,
                thinking_budget=MIMIR_THINKING_BUDGET,
                system_prompt_override=MIMIR_STRESS_TEST_PROMPT,
                max_iterations=15,
            )

            elapsed = time.time() - start_time

            # Track costs
            try:
                from backend.heartbeat.daily_tracker import DailyTracker
                tracker = DailyTracker()
                tracker.record_cycle(
                    schedule_type="mimir_stress_test",
                    input_tokens=result.usage.get("input_tokens", 0),
                    output_tokens=result.usage.get("output_tokens", 0),
                    model=MIMIR_MODEL,
                )
            except Exception:
                pass

            # Parse response
            stress_result = _parse_stress_response(result.response)
            stress_result["elapsed_seconds"] = round(elapsed, 1)
            stress_result["tools_called"] = list(dict.fromkeys(result.tools_called))

            # Telegram notification
            if send_telegram:
                try:
                    risk = stress_result.get("risk_level", "?")
                    risks = stress_result.get("top_risks", [])
                    risks_str = "\n".join(f"• {r}" for r in risks[:3])
                    emoji = {"low": "🟢", "moderate": "🟡", "high": "🟠", "critical": "🔴"}.get(risk, "❓")
                    await send_telegram({
                        "message": f"🛡️ Mimir Stress Test\n\n{emoji} Risk: {risk.upper()}\n\n{risks_str}"
                    })
                except Exception:
                    pass

            return stress_result

        except Exception as e:
            logger.exception(f"Mimir stress test failed: {e}")
            return {
                "risk_level": "moderate",
                "top_risks": [f"Stress test failed: {str(e)[:200]}"],
                "action_items": [],
                "correlation_warning": None,
                "error": True,
            }

    return execute_consult_mimir, execute_stress_test_mimir
