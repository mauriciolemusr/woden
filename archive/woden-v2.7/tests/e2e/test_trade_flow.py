"""
Woden Trading Assistant - End-to-End Trade Flow Test

Exercises the full trade chain with mocked dependencies:
1. User sends chat message asking Woden to buy AAPL
2. Agent proposes trade (mock Claude API returns tool_use for place_order)
3. Approval gate intercepts, emits approval_required event
4. User approves via API endpoint
5. Order sent to broker (mock broker returns fill)
6. Execution logged
7. Memory updated with trade journal entry

Uses pytest + pytest-asyncio. All external dependencies are mocked.
"""

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from backend.ai.agent import AgentEvent, AgentResult, run_agent
from backend.ai.client import ClaudeResponse, ToolCall
from backend.trading.approval_gate import ApprovalGate
from backend.trading.execution import ExecutionEngine, ExecutionResult, PaperBroker
from backend.trading.confirmation import (
    ConfirmationFlow,
    ConfirmationAction,
    ConfirmationMatcher,
    ConfirmationRequest,
    ConfirmationResult,
)
from backend.models.enums import OrderSide, OrderType, OrderStatus


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def approval_gate():
    """Create an ApprovalGate with a mock broadcast."""
    broadcast = AsyncMock()
    gate = ApprovalGate(websocket_broadcast=broadcast)
    return gate


@pytest.fixture
def paper_broker():
    """Create a paper broker for simulated execution."""
    return PaperBroker()


@pytest.fixture
def execution_engine(paper_broker):
    """Create an execution engine with a paper broker."""
    return ExecutionEngine(
        broker=paper_broker,
        account_id="test_account",
    )


@pytest.fixture
def mock_claude_client():
    """Create a mock Claude client that returns predetermined responses."""
    client = AsyncMock()
    return client


@pytest.fixture
def mock_tool_executors():
    """Create mock tool executors for the agent loop."""
    place_order_mock = AsyncMock(return_value={
        "status": "filled",
        "broker_order_id": "PAPER_00000001",
        "symbol": "AAPL",
        "quantity": 10,
        "fill_price": 185.50,
    })

    get_quote_mock = AsyncMock(return_value={
        "symbol": "AAPL",
        "last_price": 185.50,
        "bid": 185.45,
        "ask": 185.55,
        "volume": 50000000,
    })

    write_memory_mock = AsyncMock(return_value={
        "status": "success",
        "file_path": "journal/2026-02.md",
    })

    return {
        "place_order": place_order_mock,
        "get_quote": get_quote_mock,
        "write_memory": write_memory_mock,
    }


@pytest.fixture
def place_order_tool_schema():
    """The place_order tool schema in Claude tool_use format."""
    return {
        "name": "place_order",
        "description": "Place a stock order.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "action": {"type": "string", "enum": ["buy", "sell"]},
                "quantity": {"type": "integer"},
                "order_type": {"type": "string", "enum": ["market", "limit"]},
                "limit_price": {"type": "number"},
            },
            "required": ["ticker", "action", "quantity", "order_type"],
        },
    }


def _make_claude_response(
    content: str = "",
    tool_calls: list[ToolCall] | None = None,
    stop_reason: str = "end_turn",
) -> ClaudeResponse:
    """Helper to create a mock ClaudeResponse."""
    return ClaudeResponse(
        content=content,
        model="claude-sonnet-4-5-20250929",
        input_tokens=100,
        output_tokens=50,
        stop_reason=stop_reason,
        latency_ms=200.0,
        tool_calls=tool_calls or [],
    )


# =============================================================================
# Test: Full trade chain through the agent loop
# =============================================================================


class TestFullTradeChain:
    """Test the complete trade flow from user message to execution."""

    @pytest.mark.asyncio
    async def test_agent_proposes_trade_via_tool_use(self, mock_claude_client):
        """
        Step 1-2: Send chat message → Agent returns tool_use for place_order.
        """
        tool_call = ToolCall(
            id="toolu_test_001",
            name="place_order",
            input={
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 10,
                "order_type": "market",
            },
        )

        # First call: Claude returns a tool_use block
        response_with_tool = _make_claude_response(
            content="I'll buy 10 shares of AAPL for you.",
            tool_calls=[tool_call],
            stop_reason="tool_use",
        )
        # Second call: Claude returns final text after seeing tool result
        response_final = _make_claude_response(
            content="Done! I've placed the order for 10 shares of AAPL.",
        )
        mock_claude_client.send_messages = AsyncMock(
            side_effect=[response_with_tool, response_final]
        )

        events: list[AgentEvent] = []

        async def capture_event(event: AgentEvent):
            events.append(event)

        mock_executor = AsyncMock(return_value={
            "status": "filled",
            "broker_order_id": "PAPER_00000001",
        })

        result = await run_agent(
            user_message="Buy 10 shares of AAPL",
            conversation_history=[],
            context={},
            tools=[{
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
            }],
            tool_executors={"place_order": mock_executor},
            on_event=capture_event,
            client=mock_claude_client,
        )

        # Verify result
        assert result.response is not None
        assert "place_order" in result.tools_called
        assert result.usage["total_tokens"] > 0

        # Verify events were emitted
        event_types = [e.type for e in events]
        assert "thinking" in event_types
        assert "tool_start" in event_types
        assert "tool_end" in event_types

        # Verify the tool was called with correct input
        mock_executor.assert_called_once()
        call_args = mock_executor.call_args[0][0]
        assert call_args["ticker"] == "AAPL"
        assert call_args["action"] == "buy"
        assert call_args["quantity"] == 10

    @pytest.mark.asyncio
    async def test_approval_gate_intercepts_place_order(self, approval_gate, mock_claude_client):
        """
        Step 3: When approval gate is active, place_order triggers
        approval_required event instead of immediate execution.
        """
        tool_call = ToolCall(
            id="toolu_approval_001",
            name="place_order",
            input={
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 10,
                "order_type": "market",
            },
        )

        response_with_tool = _make_claude_response(
            content="Let me buy AAPL for you.",
            tool_calls=[tool_call],
            stop_reason="tool_use",
        )
        response_final = _make_claude_response(
            content="The order has been approved and executed.",
        )
        mock_claude_client.send_messages = AsyncMock(
            side_effect=[response_with_tool, response_final]
        )

        events: list[AgentEvent] = []

        async def capture_event(event: AgentEvent):
            events.append(event)

        mock_executor = AsyncMock(return_value={
            "status": "filled",
            "broker_order_id": "PAPER_00000001",
        })

        # Auto-approve in the background after a short delay
        async def auto_approve():
            # Wait for proposal to be created
            for _ in range(50):
                pending = approval_gate.get_pending_proposals()
                if pending:
                    proposal_id = pending[0]["proposal_id"]
                    await approval_gate.approve(proposal_id, source="test")
                    return
                await asyncio.sleep(0.05)

        approve_task = asyncio.create_task(auto_approve())

        result = await run_agent(
            user_message="Buy 10 shares of AAPL",
            conversation_history=[],
            context={},
            tools=[{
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
            }],
            tool_executors={"place_order": mock_executor},
            on_event=capture_event,
            client=mock_claude_client,
            approval_gate=approval_gate,
        )

        await approve_task

        # Verify approval_required event was emitted
        event_types = [e.type for e in events]
        assert "approval_required" in event_types

        # Verify tool was executed AFTER approval
        mock_executor.assert_called_once()

        # Verify the broadcast was called with approval_required
        broadcast_calls = approval_gate._broadcast.call_args_list
        approval_calls = [
            c for c in broadcast_calls if c[0][0] == "approval_required"
        ]
        assert len(approval_calls) >= 1
        payload = approval_calls[0][0][1]
        assert payload["tool_name"] == "place_order"
        assert payload["order"] == tool_call.input
        assert "proposal_id" in payload
        assert "expires_at" in payload

    @pytest.mark.asyncio
    async def test_approval_gate_rejection_feeds_back_to_agent(
        self, approval_gate, mock_claude_client
    ):
        """
        When user rejects, the rejection reason is fed back to Claude
        as the tool result instead of executing the tool.
        """
        tool_call = ToolCall(
            id="toolu_reject_001",
            name="place_order",
            input={
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 10,
                "order_type": "market",
            },
        )

        response_with_tool = _make_claude_response(
            content="Proposing AAPL buy.",
            tool_calls=[tool_call],
            stop_reason="tool_use",
        )
        response_final = _make_claude_response(
            content="Understood, the trade was rejected. Let me know if you change your mind.",
        )
        mock_claude_client.send_messages = AsyncMock(
            side_effect=[response_with_tool, response_final]
        )

        mock_executor = AsyncMock()

        # Auto-reject
        async def auto_reject():
            for _ in range(50):
                pending = approval_gate.get_pending_proposals()
                if pending:
                    proposal_id = pending[0]["proposal_id"]
                    await approval_gate.reject(
                        proposal_id, reason="Too risky", source="test"
                    )
                    return
                await asyncio.sleep(0.05)

        reject_task = asyncio.create_task(auto_reject())

        events: list[AgentEvent] = []

        result = await run_agent(
            user_message="Buy 10 shares of AAPL",
            conversation_history=[],
            context={},
            tools=[{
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
            }],
            tool_executors={"place_order": mock_executor},
            on_event=lambda e: events.append(e) or asyncio.sleep(0),
            client=mock_claude_client,
            approval_gate=approval_gate,
        )

        await reject_task

        # Tool should NOT have been executed
        mock_executor.assert_not_called()

        # Claude should have received the rejection as tool result
        # (the second send_messages call should include rejection in messages)
        assert mock_claude_client.send_messages.call_count == 2
        second_call_messages = mock_claude_client.send_messages.call_args_list[1]
        # The messages kwarg contains the tool_result with rejection info
        messages = second_call_messages.kwargs.get("messages", second_call_messages.args[0] if second_call_messages.args else [])
        # Find the user message with tool_result
        tool_result_msgs = [
            m for m in messages
            if m.get("role") == "user" and isinstance(m.get("content"), list)
        ]
        assert len(tool_result_msgs) > 0
        tool_result_content = tool_result_msgs[-1]["content"][0]["content"]
        assert "rejected" in tool_result_content.lower()


class TestApprovalGateAPI:
    """Test the approval gate approve/reject endpoints."""

    @pytest.mark.asyncio
    async def test_create_and_approve_proposal(self, approval_gate):
        """Create a proposal and approve it via the gate API."""
        proposal = await approval_gate.create_proposal(
            tool_name="place_order",
            tool_input={
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 10,
                "order_type": "market",
            },
        )

        assert proposal["status"] == "pending_approval"
        assert "proposal_id" in proposal
        proposal_id = proposal["proposal_id"]

        # Verify it's in pending list
        pending = approval_gate.get_pending_proposals()
        assert len(pending) == 1
        assert pending[0]["proposal_id"] == proposal_id

        # Approve
        success = await approval_gate.approve(proposal_id, source="ui")
        assert success is True

        # Verify resolution
        stored_proposal = approval_gate.get_proposal(proposal_id)
        assert stored_proposal.status == "approved"
        assert stored_proposal.approved_by == "ui"

        # No longer pending
        pending = approval_gate.get_pending_proposals()
        assert len(pending) == 0

    @pytest.mark.asyncio
    async def test_create_and_reject_proposal(self, approval_gate):
        """Create a proposal and reject it."""
        proposal = await approval_gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "TSLA", "action": "buy", "quantity": 5, "order_type": "market"},
        )
        proposal_id = proposal["proposal_id"]

        success = await approval_gate.reject(
            proposal_id, reason="Position too large", source="whatsapp"
        )
        assert success is True

        stored = approval_gate.get_proposal(proposal_id)
        assert stored.status == "rejected"
        assert stored.rejection_reason == "Position too large"
        assert stored.approved_by == "whatsapp"

    @pytest.mark.asyncio
    async def test_approve_nonexistent_proposal(self, approval_gate):
        """Approving a nonexistent proposal returns False."""
        success = await approval_gate.approve("nonexistent_id")
        assert success is False

    @pytest.mark.asyncio
    async def test_double_approve_fails(self, approval_gate):
        """Cannot approve an already-approved proposal."""
        proposal = await approval_gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "AAPL", "action": "buy", "quantity": 1, "order_type": "market"},
        )
        proposal_id = proposal["proposal_id"]

        assert await approval_gate.approve(proposal_id) is True
        assert await approval_gate.approve(proposal_id) is False

    @pytest.mark.asyncio
    async def test_requires_approval_only_for_gated_tools(self, approval_gate):
        """Only place_order goes through the gate."""
        assert approval_gate.requires_approval("place_order") is True
        assert approval_gate.requires_approval("get_quote") is False
        assert approval_gate.requires_approval("write_memory") is False

    @pytest.mark.asyncio
    async def test_wait_for_resolution_returns_on_approve(self, approval_gate):
        """wait_for_resolution unblocks when the proposal is approved."""
        proposal = await approval_gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "AAPL", "action": "buy", "quantity": 5, "order_type": "market"},
        )
        proposal_id = proposal["proposal_id"]

        async def approve_after_delay():
            await asyncio.sleep(0.1)
            await approval_gate.approve(proposal_id, source="test")

        approve_task = asyncio.create_task(approve_after_delay())

        resolution = await approval_gate.wait_for_resolution(proposal_id, timeout=5.0)
        assert resolution["status"] == "approved"
        assert resolution["approved_by"] == "test"

        await approve_task

    @pytest.mark.asyncio
    async def test_websocket_broadcast_on_create(self, approval_gate):
        """Creating a proposal broadcasts approval_required via WebSocket."""
        await approval_gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "AAPL", "action": "buy", "quantity": 10, "order_type": "market"},
        )

        approval_gate._broadcast.assert_called_once()
        call_args = approval_gate._broadcast.call_args
        assert call_args[0][0] == "approval_required"
        payload = call_args[0][1]
        assert payload["tool_name"] == "place_order"
        assert payload["order"]["ticker"] == "AAPL"


class TestOrderExecution:
    """Test the order execution through the paper broker."""

    @pytest.mark.asyncio
    async def test_paper_broker_market_order(self, paper_broker):
        """Paper broker fills market orders immediately."""
        order_id = await paper_broker.place_order(
            account_id="test",
            symbol="AAPL",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
        )

        assert order_id.startswith("PAPER_")
        status = await paper_broker.get_order_status("test", order_id)
        assert status == OrderStatus.FILLED

    @pytest.mark.asyncio
    async def test_paper_broker_limit_order(self, paper_broker):
        """Paper broker creates limit orders as OPEN."""
        order_id = await paper_broker.place_order(
            account_id="test",
            symbol="AAPL",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=10,
            limit_price=Decimal("185.00"),
        )

        status = await paper_broker.get_order_status("test", order_id)
        assert status == OrderStatus.OPEN

    @pytest.mark.asyncio
    async def test_execution_engine_with_confirmed_proposal(self, execution_engine):
        """ExecutionEngine executes a confirmed proposal through the paper broker."""
        from backend.models import TradeProposal

        proposal = TradeProposal.create(
            symbol="AAPL",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
        )
        # Manually set status to CONFIRMED
        proposal = proposal.with_status(OrderStatus.CONFIRMED)

        result = await execution_engine.execute(proposal, skip_preview=True)

        assert result.success is True
        assert result.broker_order_id is not None
        assert result.broker_order_id.startswith("PAPER_")
        assert result.order is not None

    @pytest.mark.asyncio
    async def test_execution_engine_rejects_unconfirmed(self, execution_engine):
        """ExecutionEngine rejects proposals not in CONFIRMED status."""
        from backend.models import TradeProposal

        proposal = TradeProposal.create(
            symbol="AAPL",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
        )
        # Status is PROPOSED, not CONFIRMED

        result = await execution_engine.execute(proposal)

        assert result.success is False
        assert "CONFIRMED" in (result.error_message or "")


class TestConfirmationFlow:
    """Test the confirmation flow matching and state transitions."""

    def test_confirm_keywords(self):
        """Confirm keywords are recognized."""
        for word in ["yes", "y", "confirm", "ok", "do it", "approve", "go"]:
            action = ConfirmationMatcher.match(word)
            assert action == ConfirmationAction.CONFIRM, f"'{word}' should confirm"

    def test_reject_keywords(self):
        """Reject keywords are recognized."""
        for word in ["no", "n", "reject", "cancel", "stop", "pass", "deny"]:
            action = ConfirmationMatcher.match(word)
            assert action == ConfirmationAction.REJECT, f"'{word}' should reject"

    def test_case_insensitive_matching(self):
        """Matching is case-insensitive."""
        assert ConfirmationMatcher.match("YES") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("No") == ConfirmationAction.REJECT

    def test_partial_word_matching(self):
        """Words within a sentence are matched."""
        assert ConfirmationMatcher.match("yes please do it") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("no thanks") == ConfirmationAction.REJECT

    def test_empty_string_returns_none(self):
        """Empty input returns None."""
        assert ConfirmationMatcher.match("") is None

    @pytest.mark.asyncio
    async def test_confirmation_flow_confirm(self):
        """Full confirmation flow: create request, confirm, callbacks fire."""
        confirmed_ids: list[str] = []

        async def on_confirmed(pid):
            confirmed_ids.append(pid)

        flow = ConfirmationFlow(
            timeout_seconds=60,
            on_confirmed=on_confirmed,
        )

        request = flow.create_request(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=10,
            price=185.50,
            confidence=0.85,
        )

        assert request.proposal_id == "prop_001"
        assert flow.get_pending("prop_001") is not None

        result = await flow.process_response("prop_001", "yes")
        assert result.success is True
        assert result.action == ConfirmationAction.CONFIRM
        assert "prop_001" in confirmed_ids

        # No longer pending
        assert flow.get_pending("prop_001") is None

    @pytest.mark.asyncio
    async def test_confirmation_flow_reject(self):
        """Full confirmation flow: create request, reject."""
        rejected: list[tuple[str, str]] = []

        async def on_rejected(pid, reason):
            rejected.append((pid, reason))

        flow = ConfirmationFlow(
            timeout_seconds=60,
            on_rejected=on_rejected,
        )

        flow.create_request(
            proposal_id="prop_002",
            symbol="TSLA",
            side="BUY",
            quantity=5,
            confidence=0.6,
        )

        result = await flow.process_response("prop_002", "no")
        assert result.success is True
        assert result.action == ConfirmationAction.REJECT
        assert len(rejected) == 1


class TestMemoryUpdate:
    """Test that trade execution triggers memory updates."""

    @pytest.mark.asyncio
    async def test_write_memory_called_after_trade(self):
        """
        After a successful trade, the agent should be prompted to update
        memory via a post-trade reflection loop.
        """
        from backend.ai.agent import post_trade_memory_update, _is_successful_trade

        # Verify trade detection
        assert _is_successful_trade("place_order", {"status": "filled"}) is True
        assert _is_successful_trade("place_order", {"status": "rejected"}) is False
        assert _is_successful_trade("get_quote", {"price": 100}) is False

    @pytest.mark.asyncio
    async def test_post_trade_memory_update_runs_agent(self):
        """post_trade_memory_update triggers a new agent run for reflection."""
        from backend.ai.agent import post_trade_memory_update

        mock_client = AsyncMock()
        mock_client.send_messages = AsyncMock(return_value=_make_claude_response(
            content="I've updated my journal with this AAPL trade.",
        ))

        write_memory_mock = AsyncMock(return_value={"status": "success"})

        result = await post_trade_memory_update(
            trade_tool_name="place_order",
            trade_tool_input={"ticker": "AAPL", "action": "buy", "quantity": 10, "order_type": "market"},
            trade_result={"status": "filled", "fill_price": 185.50},
            conversation_history=[],
            context={},
            tools=[{
                "name": "write_memory",
                "description": "Write to memory.",
                "input_schema": {"type": "object", "properties": {}, "required": []},
            }],
            tool_executors={"write_memory": write_memory_mock},
            client=mock_client,
        )

        assert result is not None
        assert result.response is not None
        # The agent was called with a reflection prompt
        mock_client.send_messages.assert_called()
        call_kwargs = mock_client.send_messages.call_args.kwargs
        messages = call_kwargs.get("messages", [])
        # The user message should contain trade reflection context
        user_messages = [m for m in messages if m.get("role") == "user"]
        assert any("trade" in m["content"].lower() for m in user_messages if isinstance(m.get("content"), str))

    @pytest.mark.asyncio
    async def test_post_trade_memory_skips_non_trade(self):
        """post_trade_memory_update returns None for non-trade tools."""
        from backend.ai.agent import post_trade_memory_update

        result = await post_trade_memory_update(
            trade_tool_name="get_quote",
            trade_tool_input={"ticker": "AAPL"},
            trade_result={"price": 185.50},
            conversation_history=[],
            context={},
            tools=[],
            tool_executors={},
        )
        assert result is None


class TestTradeRouterAPI:
    """Test the trade router REST API endpoints using FastAPI TestClient."""

    @pytest.mark.asyncio
    async def test_approve_trade_endpoint(self):
        """POST /api/trades/trade/approve approves a pending proposal."""
        from fastapi.testclient import TestClient

        # Create a minimal app with just the trade router
        from fastapi import FastAPI
        from backend.api.trade_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/trades")

        # Set up approval gate in app state mock
        gate = ApprovalGate(websocket_broadcast=AsyncMock())

        # Create a pending proposal
        proposal = await gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "AAPL", "action": "buy", "quantity": 10, "order_type": "market"},
        )
        proposal_id = proposal["proposal_id"]

        with patch("backend.api.trade_router._get_approval_gate", return_value=gate):
            client = TestClient(app)
            response = client.post(
                f"/api/trades/trade/approve?proposal_id={proposal_id}",
                json={"source": "ui"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "approved"
        assert data["proposal_id"] == proposal_id

    @pytest.mark.asyncio
    async def test_reject_trade_endpoint(self):
        """POST /api/trades/trade/reject rejects a pending proposal."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from backend.api.trade_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/trades")

        gate = ApprovalGate(websocket_broadcast=AsyncMock())
        proposal = await gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "TSLA", "action": "sell", "quantity": 5, "order_type": "market"},
        )
        proposal_id = proposal["proposal_id"]

        with patch("backend.api.trade_router._get_approval_gate", return_value=gate):
            client = TestClient(app)
            response = client.post(
                f"/api/trades/trade/reject?proposal_id={proposal_id}",
                json={"reason": "Too volatile", "source": "whatsapp"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "rejected"
        assert data["reason"] == "Too volatile"

    @pytest.mark.asyncio
    async def test_list_pending_trades(self):
        """GET /api/trades/trade/pending returns pending proposals."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from backend.api.trade_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/trades")

        gate = ApprovalGate(websocket_broadcast=AsyncMock())
        await gate.create_proposal(
            tool_name="place_order",
            tool_input={"ticker": "AAPL", "action": "buy", "quantity": 10, "order_type": "market"},
        )

        with patch("backend.api.trade_router._get_approval_gate", return_value=gate):
            client = TestClient(app)
            response = client.get("/api/trades/trade/pending")

        assert response.status_code == 200
        data = response.json()
        assert len(data["pending"]) == 1
        assert data["pending"][0]["tool_name"] == "place_order"

    @pytest.mark.asyncio
    async def test_approve_nonexistent_returns_404(self):
        """Approving a nonexistent proposal returns 404."""
        from fastapi.testclient import TestClient
        from fastapi import FastAPI
        from backend.api.trade_router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/trades")

        gate = ApprovalGate(websocket_broadcast=AsyncMock())

        with patch("backend.api.trade_router._get_approval_gate", return_value=gate):
            client = TestClient(app)
            response = client.post(
                "/api/trades/trade/approve?proposal_id=nonexistent",
                json={"source": "ui"},
            )

        assert response.status_code == 404


class TestBuildMessage:
    """Test the human-readable message builder for proposals."""

    def test_buy_market_order(self):
        from backend.trading.approval_gate import _build_message

        msg = _build_message({
            "action": "buy",
            "quantity": 10,
            "ticker": "AAPL",
            "order_type": "market",
        })
        assert "Buy" in msg
        assert "10" in msg
        assert "AAPL" in msg
        assert "market" in msg

    def test_sell_limit_order(self):
        from backend.trading.approval_gate import _build_message

        msg = _build_message({
            "action": "sell",
            "quantity": 50,
            "ticker": "TSLA",
            "order_type": "limit",
            "limit_price": 250.00,
        })
        assert "Sell" in msg
        assert "50" in msg
        assert "TSLA" in msg
        assert "$250" in msg
