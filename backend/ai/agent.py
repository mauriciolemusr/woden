"""
Woden Trading Assistant - Agent Core

Multi-turn tool_use loop: sends messages to Claude, executes tool calls,
feeds results back, and repeats until Claude returns a final text response.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable

from backend.ai.client import ClaudeClient, ClaudeResponse, ToolCall
from backend.ai.context_builder import build_agent_context
from backend.ai.prompts import build_system_prompt
from backend.trading.approval_gate import ApprovalGate

logger = logging.getLogger(__name__)

MAX_TOOL_ITERATIONS = 10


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

    async def emit(event: AgentEvent) -> None:
        events.append(event)
        if on_event:
            await on_event(event)

    # Build dynamic context string, then assemble the system prompt
    context_str = await build_agent_context(
        positions=context.get("positions"),
        account=context.get("account"),
        market_state=context.get("market_state"),
        memory_files=context.get("memory_files"),
        recent_pnl=context.get("recent_pnl"),
    )
    tool_names = [t["name"] for t in tools] if tools else None
    system_prompt = build_system_prompt(context=context_str, tool_names=tool_names)

    # Build messages: conversation history + new user message
    messages: list[dict] = list(conversation_history)
    messages.append({"role": "user", "content": user_message})

    for iteration in range(MAX_TOOL_ITERATIONS):
        await emit(AgentEvent(type="thinking", data={"iteration": iteration}))

        response: ClaudeResponse = await client.send_messages(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools if tools else None,
        )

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
                proposal = approval_gate.create_proposal(
                    tool_call.name, tool_call.input,
                )
                await emit(AgentEvent(
                    type="approval_required",
                    tool_name=tool_call.name,
                    tool_call_id=tool_call.id,
                    data=proposal,
                ))
                return AgentResult(
                    response=response.content,
                    events=events,
                    tools_called=tools_called,
                    usage={
                        "input_tokens": total_input_tokens,
                        "output_tokens": total_output_tokens,
                        "total_tokens": total_input_tokens + total_output_tokens,
                    },
                    pending_approval=proposal,
                )

            result = await _execute_tool(tool_call, tool_executors)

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

        # Feed all tool results back as a single user message
        messages.append({"role": "user", "content": tool_results})

    # Iteration cap reached
    logger.warning(f"Agent hit max tool iterations ({MAX_TOOL_ITERATIONS})")
    await emit(AgentEvent(
        type="error",
        data={"message": f"Max tool iterations ({MAX_TOOL_ITERATIONS}) reached"},
    ))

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
    except Exception as e:
        logger.exception(f"Tool {tool_call.name} failed: {e}")
        return {"error": str(e)}


def _serialize_tool_result(result: Any) -> str:
    """Convert a tool result to a string for the tool_result message."""
    if isinstance(result, str):
        return result
    import json
    try:
        return json.dumps(result, default=str)
    except (TypeError, ValueError):
        return str(result)
