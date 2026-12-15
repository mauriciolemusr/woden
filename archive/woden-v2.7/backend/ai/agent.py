"""
Woden Trading Assistant - Agent Core

Multi-turn tool_use loop: sends messages to Claude, executes tool calls,
feeds results back, and repeats until Claude returns a final text response.
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

from backend.ai.client import ClaudeClient, ClaudeContextOverflowError, ClaudeResponse, ToolCall
from backend.ai.context_builder import build_agent_context
from backend.ai.prompts import build_system_prompt, get_static_prompt, get_dynamic_context
from backend.ai.token_budget import (
    MODEL_CONTEXT_LIMIT,
    MAX_OUTPUT_TOKENS,
    SAFETY_MARGIN,
    estimate_tokens,
    estimate_message_tokens,
)
from backend.trading.approval_gate import ApprovalGate

logger = logging.getLogger(__name__)

MAX_TOOL_ITERATIONS = 100
MAX_TOOL_RESULT_CHARS = 8000

# Tools whose successful execution triggers a post-trade memory update
TRADE_EXECUTION_TOOLS: set[str] = {"place_order", "place_option_order"}

# Tools that already deliver the response to the user (e.g. via WhatsApp).
# When these are the last tool in an iteration, skip the follow-up Claude call
# to avoid a redundant chat reply.
TERMINAL_TOOLS: set[str] = {"send_telegram_message"}


@dataclass
class AgentEvent:
    """A single event from the agent execution loop."""
    type: str  # tool_start, tool_end, thinking, error, approval_required
    tool_name: str | None = None
    tool_call_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class AgentResult:
    """Result of a full agent run."""
    response: str
    events: list[AgentEvent]
    tools_called: list[str]
    usage: dict[str, int]
    pending_approval: dict | None = None  # Set when paused for trade approval


async def run_agent(
    user_message: str,
    conversation_history: list[dict],
    context: dict,
    tools: list[dict],
    tool_executors: dict[str, Callable[..., Awaitable]],
    on_event: Callable[[AgentEvent], Awaitable[None]] | None = None,
    client: ClaudeClient | None = None,
    approval_gate: ApprovalGate | None = None,
    enable_thinking: bool = False,
    thinking_budget: int = 10000,
    system_prompt_override: str | None = None,
    max_iterations: int | None = None,
) -> AgentResult:
    """
    Run the agent core loop.

    Calls Claude with tools, executes any tool_use requests, feeds results
    back, and repeats until Claude gives a final text response or the
    iteration cap is reached.

    Args:
        user_message: The user's input message.
        conversation_history: Previous conversation messages for context.
        context: Dict with keys like positions, market_state, memory —
                 injected into the system prompt via prompts.py.
        tools: Tool schemas in Claude's tool_use format.
        tool_executors: Map of tool_name -> async function(input) -> result.
        on_event: Optional async callback for real-time event streaming.
        client: ClaudeClient instance. Created from env if not provided.
        approval_gate: ApprovalGate instance for trade approval flow.
        enable_thinking: Enable Claude's extended thinking for deeper analysis.
        thinking_budget: Max tokens for thinking (only used when enable_thinking=True).

    Returns:
        AgentResult with final response text, event log, tool list, and usage.
    """
    if client is None:
        from backend.ai.client import get_claude_client
        client = await get_claude_client()

    events: list[AgentEvent] = []
    tools_called: list[str] = []
    total_input_tokens = 0
    total_output_tokens = 0
    # Loop detection: track (tool_name, input_hash) tuples across all iterations
    _recent_tool_calls: list[tuple[str, str]] = []
    _loop_alerted_tools: set[str] = set()  # Avoid spamming same alert twice

    async def emit(event: AgentEvent) -> None:
        events.append(event)
        if on_event:
            await on_event(event)

    # Build system prompt — use override for sub-agents, otherwise build from context
    # For the main agent, split into static + dynamic blocks for prompt caching.
    if system_prompt_override:
        system_prompt = system_prompt_override
    else:
        context_str = await build_agent_context(
            positions=context.get("positions"),
            account=context.get("account"),
            market_state=context.get("market_state"),
            memory_files=context.get("memory_files"),
            recent_pnl=context.get("recent_pnl"),
            sizing=context.get("sizing"),
            broker_connected=context.get("broker_connected", False),
            conversation_summary=context.get("conversation_summary"),
            goal_progress=context.get("goal_progress"),
            broker_auth_status=context.get("broker_auth_status"),
        )
        tool_names = [t["name"] for t in tools] if tools else None
        static_prompt = get_static_prompt(tool_names)
        dynamic_context = get_dynamic_context(context_str)

        # Two system blocks: static (cached across sessions) + dynamic (cached within tool loop)
        system_prompt = [
            {"type": "text", "text": static_prompt, "cache_control": {"type": "ephemeral"}},
        ]
        if dynamic_context:
            system_prompt.append(
                {"type": "text", "text": dynamic_context, "cache_control": {"type": "ephemeral"}},
            )

    # Build messages: conversation history + new user message
    messages: list[dict] = list(conversation_history)
    messages.append({"role": "user", "content": user_message})

    # Build thinking config if enabled
    thinking_config = (
        {"type": "enabled", "budget_tokens": thinking_budget}
        if enable_thinking
        else None
    )

    # API requires max_tokens > budget_tokens (strictly greater).
    # Add 4096 headroom for actual text output; floor at 16k (docs recommend this for thinking tasks).
    # Non-thinking runs: 16000 prevents truncation on large tool calls (e.g. memory writes).
    if enable_thinking:
        effective_max_tokens = max(thinking_budget + 4096, 16000)
    else:
        effective_max_tokens = 16000

    if isinstance(system_prompt, list):
        system_prompt_tokens = sum(estimate_tokens(block["text"]) for block in system_prompt)
    else:
        system_prompt_tokens = estimate_tokens(system_prompt)

    for iteration in range(max_iterations or MAX_TOOL_ITERATIONS):
        await emit(AgentEvent(type="thinking", data={"iteration": iteration}))

        # Mid-loop context check: trim older history if approaching the limit
        if iteration > 0:
            total_est = system_prompt_tokens + sum(
                estimate_message_tokens(m) for m in messages
            )
            overflow_threshold = MODEL_CONTEXT_LIMIT - MAX_OUTPUT_TOKENS - SAFETY_MARGIN
            if total_est > overflow_threshold:
                logger.warning(
                    f"Mid-loop context at ~{total_est} tokens, trimming history"
                )
                messages = _trim_preserving_tool_loop(messages)

        iter_tool_choice = None

        try:
            response: ClaudeResponse = await client.send_messages(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools if tools else None,
                tool_choice=iter_tool_choice,
                thinking=thinking_config,
                max_tokens=effective_max_tokens,
            )
        except ClaudeContextOverflowError:
            logger.warning("Context overflow from API, emergency trim and retry")
            messages = messages[len(messages) // 2:]
            response = await client.send_messages(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools if tools else None,
                tool_choice=iter_tool_choice,
                thinking=thinking_config,
                max_tokens=effective_max_tokens,
            )

        # Emit thinking content for transparency (UI can display it)
        if response.thinking:
            await emit(AgentEvent(
                type="thinking_content",
                data={"content": response.thinking},
            ))

        total_input_tokens += response.input_tokens
        total_output_tokens += response.output_tokens

        # No tool calls — Claude is done
        if not response.has_tool_calls:
            return AgentResult(
                response=response.content,
                events=events,
                tools_called=tools_called,
                usage={
                    "input_tokens": total_input_tokens,
                    "output_tokens": total_output_tokens,
                    "total_tokens": total_input_tokens + total_output_tokens,
                },
            )

        # Claude wants to use tools — build the assistant message with all
        # content blocks (text + tool_use), then execute each tool and
        # collect tool_result blocks.
        assistant_content = _build_assistant_content(response)
        messages.append({"role": "assistant", "content": assistant_content})

        tool_results: list[dict] = []

        # Parallel tool execution when multiple tools are requested
        # Exceptions: approval-gated tools run sequentially, terminal tools run last
        _approval_gated = {"place_order", "place_option_order", "cancel_order"}
        _parallel_eligible = (
            len(response.tool_calls) > 1
            and not any(tc.name in _approval_gated for tc in response.tool_calls)
            and not any(tc.name in TERMINAL_TOOLS for tc in response.tool_calls)
            and not (approval_gate and any(approval_gate.requires_approval(tc.name) for tc in response.tool_calls))
        )

        if _parallel_eligible:
            # Execute all tools concurrently
            import asyncio as _aio

            async def _run_one(tc):
                tools_called.append(tc.name)
                await emit(AgentEvent(
                    type="tool_start", tool_name=tc.name,
                    tool_call_id=tc.id, data={"input": tc.input},
                ))
                try:
                    res = await _execute_tool(tc, tool_executors)
                except Exception as e:
                    res = {"error": str(e)}

                # Loop detection
                _ih = hashlib.md5(
                    json.dumps(tc.input, sort_keys=True, default=str).encode()
                ).hexdigest()[:8]
                _recent_tool_calls.append((tc.name, _ih))

                result_content = _serialize_tool_result(res)
                await emit(AgentEvent(
                    type="tool_end", tool_name=tc.name,
                    tool_call_id=tc.id, data={"result_preview": result_content[:500]},
                ))
                return {"type": "tool_result", "tool_use_id": tc.id, "content": result_content}

            parallel_results = await _aio.gather(
                *[_run_one(tc) for tc in response.tool_calls],
                return_exceptions=True,
            )
            for i, pr in enumerate(parallel_results):
                if isinstance(pr, Exception):
                    tc = response.tool_calls[i]
                    tool_results.append({
                        "type": "tool_result", "tool_use_id": tc.id,
                        "content": _serialize_tool_result({"error": str(pr)}),
                    })
                else:
                    tool_results.append(pr)

            # Check for terminal tools after parallel execution
            iteration_tools = {tc.name for tc in response.tool_calls}
            if iteration_tools & TERMINAL_TOOLS:
                return AgentResult(
                    response="", events=events, tools_called=tools_called,
                    usage={"input_tokens": total_input_tokens, "output_tokens": total_output_tokens,
                           "total_tokens": total_input_tokens + total_output_tokens},
                )
            messages.append({"role": "user", "content": tool_results})
            continue

        for tool_call in response.tool_calls:
            tools_called.append(tool_call.name)

            await emit(AgentEvent(
                type="tool_start",
                tool_name=tool_call.name,
                tool_call_id=tool_call.id,
                data={"input": tool_call.input},
            ))

            # --- Approval gate: intercept before execution ---
            if approval_gate and approval_gate.requires_approval(tool_call.name):
                proposal = await approval_gate.create_proposal(
                    tool_call.name, tool_call.input,
                )
                await emit(AgentEvent(
                    type="approval_required",
                    tool_name=tool_call.name,
                    tool_call_id=tool_call.id,
                    data={k: v for k, v in proposal.items() if k != "_event"},
                ))

                # Wait for user decision (non-blocking via asyncio.Event)
                resolution = await approval_gate.wait_for_resolution(
                    proposal["proposal_id"]
                )

                if resolution["status"] == "approved":
                    await emit(AgentEvent(
                        type="tool_start",
                        tool_name=tool_call.name,
                        tool_call_id=tool_call.id,
                        data={"input": tool_call.input, "approved_by": resolution.get("approved_by")},
                    ))
                    result = await _execute_tool(tool_call, tool_executors)
                else:
                    # Rejected or expired — feed rejection back to Claude
                    reason = resolution.get("rejection_reason", resolution["status"])
                    result = {
                        "status": resolution["status"],
                        "message": f"Trade {resolution['status']}: {reason}",
                    }

                result_content = _serialize_tool_result(result)
                await emit(AgentEvent(
                    type="tool_end",
                    tool_name=tool_call.name,
                    tool_call_id=tool_call.id,
                    data={"result_preview": result_content[:500]},
                ))
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_call.id,
                    "content": result_content,
                })
                continue

            result = await _execute_tool(tool_call, tool_executors)

            # Loop detection: track this call and inject warning if loop detected
            _input_hash = hashlib.md5(
                json.dumps(tool_call.input, sort_keys=True, default=str).encode()
            ).hexdigest()[:8]
            _recent_tool_calls.append((tool_call.name, _input_hash))
            if _detect_loop(_recent_tool_calls) and tool_call.name not in _loop_alerted_tools:
                _loop_alerted_tools.add(tool_call.name)
                _loop_warning = (
                    f"⚠️ SYSTEM: Loop detected — {tool_call.name} called 3× with identical parameters. "
                    f"The result will not change. Stop repeating. Read the error, reason about it, "
                    f"and try a different tool, a different input, or provide your best answer with the data you have. "
                    f"An error is data, not noise — read it like you read a chart."
                )
                if isinstance(result, dict):
                    result["__loop_warning"] = _loop_warning
                try:
                    import asyncio as _asyncio
                    from backend.ai.tools.messaging import execute_send_telegram
                    _asyncio.create_task(execute_send_telegram(
                        {"message": f"⚠️ Loop: {tool_call.name} repeated 3× with same params"}
                    ))
                except Exception:
                    pass

            result_content = _serialize_tool_result(result)

            await emit(AgentEvent(
                type="tool_end",
                tool_name=tool_call.name,
                tool_call_id=tool_call.id,
                data={"result_preview": result_content[:500]},
            ))

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_call.id,
                "content": result_content,
            })

        # If a terminal tool (e.g. send_telegram_message) was called this
        # iteration, the response was already delivered to the user externally.
        # Skip the follow-up Claude call to avoid a redundant chat reply.
        iteration_tools = {tc.name for tc in response.tool_calls}
        if iteration_tools & TERMINAL_TOOLS:
            final_text = ""
            return AgentResult(
                response=final_text,
                events=events,
                tools_called=tools_called,
                usage={
                    "input_tokens": total_input_tokens,
                    "output_tokens": total_output_tokens,
                    "total_tokens": total_input_tokens + total_output_tokens,
                },
            )

        # Feed all tool results back as a single user message
        messages.append({"role": "user", "content": tool_results})

    # Iteration cap reached
    cap = max_iterations or MAX_TOOL_ITERATIONS
    logger.warning(f"Agent hit max tool iterations ({cap})")
    await emit(AgentEvent(
        type="error",
        data={"message": f"Max tool iterations ({cap}) reached"},
    ))
    try:
        import asyncio as _asyncio
        from backend.ai.tools.messaging import execute_send_telegram
        _asyncio.create_task(execute_send_telegram(
            {"message": f"⚠️ Woden hit iteration limit ({cap} tool calls). Something got stuck."}
        ))
    except Exception:
        pass

    return AgentResult(
        response=response.content if response.content else "I've reached my processing limit for this request. Here's what I found so far.",
        events=events,
        tools_called=tools_called,
        usage={
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "total_tokens": total_input_tokens + total_output_tokens,
        },
    )


def _build_assistant_content(response: ClaudeResponse) -> list[dict]:
    """Build the assistant content blocks from a ClaudeResponse for the messages array."""
    content: list[dict] = []

    # Thinking blocks must come first and be unmodified (API uses signature for verification)
    content.extend(response.thinking_blocks)

    if response.content:
        content.append({"type": "text", "text": response.content})

    for tc in response.tool_calls:
        content.append({
            "type": "tool_use",
            "id": tc.id,
            "name": tc.name,
            "input": tc.input,
        })

    return content


async def _execute_tool(
    tool_call: ToolCall,
    executors: dict[str, Callable[..., Awaitable]],
) -> Any:
    """Execute a single tool call, returning the result or an error dict."""
    executor = executors.get(tool_call.name)
    if executor is None:
        logger.error(f"No executor registered for tool: {tool_call.name}")
        return {"error": f"Unknown tool: {tool_call.name}"}

    try:
        return await executor(tool_call.input)
    except KeyError as e:
        param = str(e).strip("'\"")
        logger.error(f"Tool {tool_call.name} missing required parameter: {param}")
        return {"error": f"Missing required parameter '{param}'. Check the tool schema and provide all required fields."}
    except Exception as e:
        logger.exception(f"Tool {tool_call.name} failed: {e}")
        return {"error": str(e)}


def _serialize_tool_result(result: Any) -> str:
    """Convert a tool result to a string for the tool_result message, with truncation."""
    if isinstance(result, str):
        text = result
    else:
        try:
            text = json.dumps(result, default=str)
        except (TypeError, ValueError):
            text = str(result)

    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + "\n...[truncated]"
    return text


def _trim_preserving_tool_loop(messages: list[dict]) -> list[dict]:
    """
    Emergency trim: drop older conversation messages while preserving
    the active tool loop (everything from the last plain user message onward).
    """
    # Find the last user message that isn't a tool_result list
    # (i.e., the actual user chat message that started this agent run)
    loop_start = 0
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, str):
                loop_start = i
                break

    # Keep everything from loop_start onward (the active tool loop)
    # and drop earlier messages
    if loop_start > 0:
        return messages[loop_start:]
    # Can't trim further — already minimal
    return messages


def _detect_loop(recent_calls: list[tuple[str, str]], window: int = 8) -> bool:
    """Detect loops in recent tool calls.

    Two detection modes:
    1. Exact loop: same (tool_name, input_hash) appears 3+ times in window.
    2. Semantic loop: same tool_name appears 4+ times in window (regardless of params).
    """
    if len(recent_calls) < 3:
        return False
    window_slice = recent_calls[-window:]

    # Exact match detection
    exact_counts: dict[tuple[str, str], int] = {}
    for call in window_slice:
        exact_counts[call] = exact_counts.get(call, 0) + 1
    if any(v >= 3 for v in exact_counts.values()):
        return True

    # Semantic detection: same tool name 4+ times regardless of params
    name_counts: dict[str, int] = {}
    for name, _ in window_slice:
        name_counts[name] = name_counts.get(name, 0) + 1
    if any(v >= 4 for v in name_counts.values()):
        return True

    return False


def _is_successful_trade(tool_name: str, result: Any) -> bool:
    """Check if a tool result represents a successful trade execution."""
    if tool_name not in TRADE_EXECUTION_TOOLS:
        return False
    if isinstance(result, dict):
        return result.get("status") != "rejected" and "error" not in result
    return True


def _build_trade_reflection_prompt(tool_name: str, tool_input: dict, result: Any) -> str:
    """
    Build a system message prompting the agent to reflect on a completed trade.

    The agent uses this to update its memory bank — journal entry, watchlist,
    lessons learned — all via its existing write_memory tool calls.
    """
    result_str = _serialize_tool_result(result)

    return (
        f"Trade executed successfully.\n\n"
        f"**Tool:** {tool_name}\n"
        f"**Input:** {json.dumps(tool_input, default=str)}\n"
        f"**Result:** {result_str}\n\n"
        f"Update your memory bank in this order:\n"
        f"1. Add this trade to your journal with your reasoning and conviction level.\n"
        f"2. Update the watchlist status for this symbol.\n"
        f"3. Note any lessons — what made you pull the trigger, "
        f"and what you'd watch for next time.\n"
        f"4. Write positions/{{TICKER}}.md — compact thesis card. Format:\n"
        f"   ## {{TICKER}} — {{TYPE}} — ACTIVE\n"
        f"   Opened: {{date}} | Entry: {{price}} | Stop: {{stop}} | Exit target: {{target}}\n"
        f"   Thesis: {{one sentence}}\n"
        f"   Regime at entry: {{regime}} ({{confidence}})\n"
        f"   Last update: {{today}}\n"
        f"5. Clear session_state.md by writing an empty string — task complete.\n\n"
        f"Use write_memory for steps 1-5. Execute all steps."
    )


async def post_trade_memory_update(
    trade_tool_name: str,
    trade_tool_input: dict,
    trade_result: Any,
    conversation_history: list[dict],
    context: dict,
    tools: list[dict],
    tool_executors: dict[str, Callable[..., Awaitable]],
    on_event: Callable[[AgentEvent], Awaitable[None]] | None = None,
    client: ClaudeClient | None = None,
    approval_gate: ApprovalGate | None = None,
) -> AgentResult | None:
    """
    Post-trade hook: prompt the agent to reflect and update memory.

    Runs within the agent's current conversation by injecting a system
    message after a successful trade execution. The agent responds with
    write_memory tool calls to persist journal entries, watchlist updates,
    and lessons learned.

    This is NOT a separate process — it extends the current conversation
    with a reflection turn.

    Args:
        trade_tool_name: Name of the trade tool that was executed.
        trade_tool_input: Input that was passed to the trade tool.
        trade_result: Result returned by the trade tool.
        conversation_history: Current conversation messages.
        context: Agent context dict (positions, memory, etc.).
        tools: Available tool schemas (must include write_memory).
        tool_executors: Tool executor map.
        on_event: Event streaming callback.
        client: ClaudeClient instance.
        approval_gate: ApprovalGate instance (defense in depth).

    Returns:
        AgentResult from the reflection turn, or None if skipped.
    """
    if not _is_successful_trade(trade_tool_name, trade_result):
        return None

    reflection_prompt = _build_trade_reflection_prompt(
        trade_tool_name, trade_tool_input, trade_result,
    )

    logger.info(f"Post-trade memory update: prompting agent to reflect on {trade_tool_name}")

    return await run_agent(
        user_message=reflection_prompt,
        conversation_history=conversation_history,
        context=context,
        tools=tools,
        tool_executors=tool_executors,
        on_event=on_event,
        client=client,
        approval_gate=approval_gate,
    )
