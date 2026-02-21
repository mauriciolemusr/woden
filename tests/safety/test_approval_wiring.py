"""
Woden Trading Assistant - Approval Gate Wiring Tests

Verifies that run_agent() actually intercepts place_order calls through
the ApprovalGate when it's provided. These tests catch the bug where
callers (chat_router, heartbeat runner) forgot to pass the gate.

This is the integration layer — approval_gate.py is unit-tested separately.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.ai.agent import run_agent, AgentEvent
from backend.ai.client import ClaudeResponse, ToolCall
from backend.trading.approval_gate import ApprovalGate


# ── Helpers ──────────────────────────────────────────────────────────────

PLACE_ORDER_SCHEMA = {
    "name": "place_order",
    "description": "Place a stock order.",
    "input_schema": {
        "type": "object",
        "properties": {
            "ticker": {"type": "string"},
            "action": {"type": "string"},
            "quantity": {"type": "integer"},
            "order_type": {"type": "string"},
        },
        "required": ["ticker", "action", "quantity", "order_type"],
    },
}

SAMPLE_ORDER_INPUT = {
    "ticker": "AAPL",
    "action": "buy",
    "quantity": 10,
    "order_type": "market",
}


def _make_tool_call_response(tool_name: str, tool_input: dict) -> ClaudeResponse:
    """Build a ClaudeResponse that requests a single tool call."""
    return ClaudeResponse(
        content="",
        model="test",
        input_tokens=100,
        output_tokens=50,
        stop_reason="tool_use",
        latency_ms=100,
        tool_calls=[ToolCall(id="tc_001", name=tool_name, input=tool_input)],
    )


def _make_text_response(text: str) -> ClaudeResponse:
    """Build a ClaudeResponse with final text (no tool calls)."""
    return ClaudeResponse(
        content=text,
        model="test",
        input_tokens=100,
        output_tokens=50,
        stop_reason="end_turn",
        latency_ms=100,
        tool_calls=[],
    )


def _mock_client_with_responses(*responses: ClaudeResponse) -> AsyncMock:
    """Create a mock ClaudeClient that returns responses in order."""
    client = AsyncMock()
    client.send_messages = AsyncMock(side_effect=list(responses))
    return client


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture
def gate() -> ApprovalGate:
    return ApprovalGate()


@pytest.fixture
def order_executor() -> AsyncMock:
    """Mock executor for place_order that returns a successful execution."""
    executor = AsyncMock(return_value={
        "status": "filled",
        "order_id": "12345",
        "message": "Order executed",
    })
    return executor


# =========================================================================
# 1. Gate intercepts place_order in agent loop
# =========================================================================

class TestAgentLoopInterception:
    """Verify run_agent pauses on place_order when gate is provided."""

    @pytest.mark.asyncio
    async def test_place_order_triggers_approval_required_event(self, gate, order_executor):
        """When gate is wired, place_order emits approval_required event."""
        client = _mock_client_with_responses(
            _make_tool_call_response("place_order", SAMPLE_ORDER_INPUT),
            _make_text_response("Trade submitted."),
        )

        events: list[AgentEvent] = []

        async def capture_event(event: AgentEvent):
            events.append(event)
            # Auto-approve so the loop completes
            if event.type == "approval_required":
                await gate.approve(event.data["proposal_id"])

        result = await run_agent(
            user_message="Buy 10 AAPL",
            conversation_history=[],
            context={},
            tools=[PLACE_ORDER_SCHEMA],
            tool_executors={"place_order": order_executor},
            on_event=capture_event,
            client=client,
            approval_gate=gate,
        )

        event_types = [e.type for e in events]
        assert "approval_required" in event_types

    @pytest.mark.asyncio
    async def test_approved_trade_executes(self, gate, order_executor):
        """After approval, the tool executor is called."""
        client = _mock_client_with_responses(
            _make_tool_call_response("place_order", SAMPLE_ORDER_INPUT),
            _make_text_response("Trade filled."),
        )

        async def auto_approve(event: AgentEvent):
            if event.type == "approval_required":
                await gate.approve(event.data["proposal_id"])

        await run_agent(
            user_message="Buy 10 AAPL",
            conversation_history=[],
            context={},
            tools=[PLACE_ORDER_SCHEMA],
            tool_executors={"place_order": order_executor},
            on_event=auto_approve,
            client=client,
            approval_gate=gate,
        )

        order_executor.assert_called_once()

    @pytest.mark.asyncio
    async def test_rejected_trade_does_not_execute(self, gate, order_executor):
        """After rejection, the tool executor is NOT called."""
        client = _mock_client_with_responses(
            _make_tool_call_response("place_order", SAMPLE_ORDER_INPUT),
            _make_text_response("Trade rejected."),
        )

        async def auto_reject(event: AgentEvent):
            if event.type == "approval_required":
                await gate.reject(event.data["proposal_id"], reason="Too risky")

        result = await run_agent(
            user_message="Buy 10 AAPL",
            conversation_history=[],
            context={},
            tools=[PLACE_ORDER_SCHEMA],
            tool_executors={"place_order": order_executor},
            on_event=auto_reject,
            client=client,
            approval_gate=gate,
        )

        order_executor.assert_not_called()

    @pytest.mark.asyncio
    async def test_rejection_reason_fed_back_to_claude(self, gate, order_executor):
        """Rejection feeds the reason back as a tool_result for Claude to see."""
        tool_results_seen: list[str] = []

        client = AsyncMock()

        # First call: Claude asks to place_order
        # Second call: receives tool result (rejection), returns final text
        call_count = 0

        async def mock_send_messages(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return _make_tool_call_response("place_order", SAMPLE_ORDER_INPUT)
            else:
                # Capture the tool result that was fed back
                messages = kwargs.get("messages", [])
                for msg in messages:
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        for block in content:
                            if block.get("type") == "tool_result":
                                tool_results_seen.append(block.get("content", ""))
                return _make_text_response("Understood, trade rejected.")

        client.send_messages = AsyncMock(side_effect=mock_send_messages)

        async def auto_reject(event: AgentEvent):
            if event.type == "approval_required":
                await gate.reject(event.data["proposal_id"], reason="Position too large")

        await run_agent(
            user_message="Buy 10 AAPL",
            conversation_history=[],
            context={},
            tools=[PLACE_ORDER_SCHEMA],
            tool_executors={"place_order": order_executor},
            on_event=auto_reject,
            client=client,
            approval_gate=gate,
        )

        assert any("rejected" in r.lower() for r in tool_results_seen)


# =========================================================================
# 2. No gate = no interception (the bug we fixed)
# =========================================================================

class TestNoGateBypass:
    """Verify that without a gate, place_order executes directly."""

    @pytest.mark.asyncio
    async def test_no_gate_executes_directly(self, order_executor):
        """Without approval_gate, place_order executor is called immediately."""
        client = _mock_client_with_responses(
            _make_tool_call_response("place_order", SAMPLE_ORDER_INPUT),
            _make_text_response("Done."),
        )

        await run_agent(
            user_message="Buy 10 AAPL",
            conversation_history=[],
            context={},
            tools=[PLACE_ORDER_SCHEMA],
            tool_executors={"place_order": order_executor},
            client=client,
            # approval_gate NOT provided
        )

        # Without gate, executor is called directly
        order_executor.assert_called_once()


# =========================================================================
# 3. Non-gated tools pass through even with gate active
# =========================================================================

class TestNonGatedToolsPassthrough:
    """Non-trade tools should never be intercepted."""

    @pytest.mark.asyncio
    async def test_get_quote_not_intercepted(self, gate):
        """get_quote runs immediately even when gate is wired."""
        get_quote_schema = {
            "name": "get_quote",
            "description": "Get a stock quote.",
            "input_schema": {
                "type": "object",
                "properties": {"ticker": {"type": "string"}},
                "required": ["ticker"],
            },
        }

        quote_executor = AsyncMock(return_value={
            "symbol": "AAPL", "last_price": 150.0,
        })

        client = _mock_client_with_responses(
            _make_tool_call_response("get_quote", {"ticker": "AAPL"}),
            _make_text_response("AAPL is at $150."),
        )

        events: list[AgentEvent] = []

        async def capture(e: AgentEvent):
            events.append(e)

        await run_agent(
            user_message="What's AAPL at?",
            conversation_history=[],
            context={},
            tools=[get_quote_schema],
            tool_executors={"get_quote": quote_executor},
            on_event=capture,
            client=client,
            approval_gate=gate,
        )

        quote_executor.assert_called_once()
        assert not any(e.type == "approval_required" for e in events)
