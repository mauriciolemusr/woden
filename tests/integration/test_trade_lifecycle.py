"""
Woden Trading Assistant - Full Trade Lifecycle Integration Tests

End-to-end tests for the complete trade lifecycle:
Proposal -> Confirmation -> Execution -> Memory -> Evolution

Uses mocked external services (E*Trade, Claude) for reliable testing.
"""

import pytest
import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend.models.enums import (
    OrderStatus,
    OrderSide,
    OrderType,
    TradingMode,
    ConfirmationStatus,
)
from backend.trading.state_machine import OrderStateMachine, OrderState
from backend.trading.confirmation import ConfirmationFlow, ConfirmationAction
from backend.memory.journal import TradeJournal, TradeEntry, TradeOutcome
from backend.memory.manager import MemoryManager
from backend.evolution.guardrails import EvolutionGuardrails, GuardrailConfig


class MockBrokerClient:
    """Mock E*Trade broker for testing."""

    def __init__(self):
        self.orders = {}
        self.next_order_id = 1
        self.account_balance = Decimal("100000.00")
        self.positions = {}
        self.quotes = {
            "AAPL": {"last": 150.00, "bid": 149.95, "ask": 150.05},
            "NVDA": {"last": 890.00, "bid": 889.50, "ask": 890.50},
            "MSFT": {"last": 412.00, "bid": 411.90, "ask": 412.10},
        }

    async def get_quote(self, symbol: str):
        return self.quotes.get(symbol, {"last": 100.00, "bid": 99.90, "ask": 100.10})

    async def preview_order(self, **kwargs):
        quantity = kwargs.get("quantity", 0)
        price = kwargs.get("limit_price") or self.quotes.get(kwargs["symbol"], {}).get("ask", 100)
        return {
            "preview_id": f"preview_{self.next_order_id}",
            "estimated_total": quantity * price,
            "commission": 0.00,
        }

    async def place_order(self, **kwargs):
        order_id = f"order_{self.next_order_id}"
        self.next_order_id += 1

        order_type = kwargs.get("order_type", "market")
        status = "FILLED" if order_type.lower() == "market" else "OPEN"
        fill_price = self.quotes.get(kwargs["symbol"], {}).get("last", 100)

        order = {
            "order_id": order_id,
            "symbol": kwargs["symbol"],
            "side": kwargs["side"],
            "quantity": kwargs["quantity"],
            "order_type": order_type,
            "status": status,
            "filled_quantity": kwargs["quantity"] if status == "FILLED" else 0,
            "average_fill_price": fill_price if status == "FILLED" else None,
            "created_at": datetime.utcnow(),
        }
        self.orders[order_id] = order
        return order

    async def get_order_status(self, order_id: str):
        return self.orders.get(order_id, {"status": "NOT_FOUND"})

    async def cancel_order(self, order_id: str):
        if order_id in self.orders:
            self.orders[order_id]["status"] = "CANCELLED"
            return {"success": True}
        return {"success": False}


class MockClaudeClient:
    """Mock Claude AI client for testing."""

    def __init__(self):
        self.analysis_responses = {}

    def set_analysis(self, symbol: str, response: dict):
        self.analysis_responses[symbol] = response

    async def analyze_opportunity(self, symbol: str, **kwargs):
        default = {
            "recommendation": "BUY",
            "confidence": 0.75,
            "rationale": "Test analysis",
            "entry_price": 150.00,
            "stop_loss": 145.00,
            "take_profit": 160.00,
        }
        return self.analysis_responses.get(symbol, default)


class TestTradeLifecycleHappyPath:
    """Test the complete happy path of a trade lifecycle."""

    @pytest.fixture
    def broker(self):
        return MockBrokerClient()

    @pytest.fixture
    def claude(self):
        return MockClaudeClient()

    @pytest.fixture
    def confirmation_flow(self):
        return ConfirmationFlow(timeout_seconds=60)

    @pytest.fixture
    def guardrails(self):
        return EvolutionGuardrails(GuardrailConfig())

    @pytest.fixture
    async def memory_manager(self, tmp_path):
        manager = MemoryManager(memory_dir=tmp_path / ".woden-memory")
        await manager.initialize()
        yield manager
        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_complete_buy_trade_lifecycle(
        self, broker, claude, confirmation_flow, guardrails, memory_manager
    ):
        """Test complete lifecycle of a buy trade."""
        # Step 1: Create proposal
        proposal_id = "prop_001"
        symbol = "AAPL"

        # Get analysis from Claude
        analysis = await claude.analyze_opportunity(symbol)

        # Check guardrails allow the trade
        confidence_check = guardrails.check_confidence_to_propose(analysis["confidence"])
        assert confidence_check.passed, "Confidence check should pass"

        position_check = guardrails.check_position_size(
            position_value=15000,  # 100 shares * $150
            portfolio_value=100000,
        )
        assert position_check.passed, "Position size check should pass"

        # Step 2: Create order state
        order_state = OrderStateMachine.create(proposal_id)
        assert order_state.current_status == OrderStatus.PROPOSED

        # Step 3: Send for confirmation
        order_state = order_state.transition_to(OrderStatus.PENDING_CONFIRMATION)

        request = confirmation_flow.create_request(
            proposal_id=proposal_id,
            symbol=symbol,
            side="BUY",
            quantity=100,
            price=analysis["entry_price"],
            confidence=analysis["confidence"],
        )
        assert request.status == ConfirmationStatus.PENDING

        # Step 4: User confirms
        result = await confirmation_flow.process_response(proposal_id, "yes")
        assert result.action == ConfirmationAction.CONFIRM
        assert result.success

        order_state = order_state.transition_to(OrderStatus.CONFIRMED)
        assert order_state.current_status == OrderStatus.CONFIRMED

        # Step 5: Submit to broker
        order_state = order_state.transition_to(OrderStatus.SUBMITTED)

        order_result = await broker.place_order(
            symbol=symbol,
            side="BUY",
            order_type="MARKET",
            quantity=100,
        )
        assert order_result["status"] == "FILLED"

        # Step 6: Update state to filled
        order_state = order_state.transition_to(OrderStatus.FILLED)
        assert order_state.is_terminal()

        # Step 7: Log to memory
        trade_entry = TradeEntry(
            id="trade_001",
            proposal_id=proposal_id,
            order_id=order_result["order_id"],
            symbol=symbol,
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=100,
            entry_price=Decimal(str(order_result["average_fill_price"])),
            strategy="momentum_breakout",
            confidence_at_entry=analysis["confidence"],
            rationale=analysis["rationale"],
            outcome=TradeOutcome.PENDING,
            proposed_at=datetime.utcnow() - timedelta(minutes=5),
            confirmed_at=datetime.utcnow() - timedelta(minutes=4),
            entered_at=datetime.utcnow(),
            status=OrderStatus.FILLED,
        )

        await memory_manager.journal.append(trade_entry)
        await memory_manager.journal.flush()

        # Verify trade is in journal
        retrieved = await memory_manager.journal.get_entry("trade_001")
        assert retrieved is not None
        assert retrieved.symbol == "AAPL"

    @pytest.mark.asyncio
    async def test_rejection_path(self, broker, confirmation_flow):
        """Test trade rejection by user."""
        proposal_id = "prop_002"

        # Create order state
        order_state = OrderStateMachine.create(proposal_id)
        order_state = order_state.transition_to(OrderStatus.PENDING_CONFIRMATION)

        # Create confirmation request
        confirmation_flow.create_request(
            proposal_id=proposal_id,
            symbol="NVDA",
            side="BUY",
            quantity=50,
        )

        # User rejects
        result = await confirmation_flow.process_response(proposal_id, "no")
        assert result.action == ConfirmationAction.REJECT

        # Transition to rejected
        order_state = order_state.transition_to(OrderStatus.REJECTED)
        assert order_state.is_terminal()

        # Verify no order placed
        assert len(broker.orders) == 0

    @pytest.mark.asyncio
    async def test_expiry_path(self, confirmation_flow):
        """Test trade expiry due to timeout."""
        proposal_id = "prop_003"

        # Create request with very short timeout
        confirmation_flow.create_request(
            proposal_id=proposal_id,
            symbol="MSFT",
            side="BUY",
            quantity=25,
            timeout_seconds=1,  # 1 second timeout
        )

        # Wait for expiry
        await asyncio.sleep(1.5)

        # Try to confirm - should fail
        result = await confirmation_flow.process_response(proposal_id, "yes")
        assert not result.success
        assert "expired" in result.reason.lower()


class TestTradeLifecycleEdgeCases:
    """Test edge cases and error handling in trade lifecycle."""

    @pytest.fixture
    def broker(self):
        return MockBrokerClient()

    @pytest.fixture
    def guardrails(self):
        return EvolutionGuardrails(GuardrailConfig())

    @pytest.mark.asyncio
    async def test_position_size_violation(self, broker, guardrails):
        """Test trade blocked due to position size violation."""
        # Try to buy too large a position
        position_check = guardrails.check_position_size(
            position_value=50000,  # 50% of portfolio
            portfolio_value=100000,
        )

        assert not position_check.passed
        assert "position_value" in position_check.clamped_values

    @pytest.mark.asyncio
    async def test_daily_loss_limit_reached(self, guardrails):
        """Test trading blocked when daily loss limit reached."""
        # Simulate accumulated losses
        loss_check = guardrails.check_daily_loss(current_loss=3000)

        assert not loss_check.passed
        assert any(v.severity == "critical" for v in loss_check.violations)

    @pytest.mark.asyncio
    async def test_confidence_too_low(self, guardrails):
        """Test proposal blocked due to low confidence."""
        confidence_check = guardrails.check_confidence_to_propose(confidence=0.50)

        assert not confidence_check.passed

    @pytest.mark.asyncio
    async def test_max_positions_reached(self, guardrails):
        """Test proposal blocked when max positions reached."""
        position_check = guardrails.check_concurrent_positions(current_count=5)

        assert not position_check.passed


class TestStateTransitionIntegrity:
    """Test state transition integrity throughout lifecycle."""

    def test_cannot_skip_confirmation(self):
        """Test that confirmation step cannot be skipped."""
        state = OrderStateMachine.create("order_001")

        # Try to go directly to CONFIRMED (skipping PENDING_CONFIRMATION)
        from backend.trading.state_machine import StateTransitionError

        with pytest.raises(StateTransitionError):
            state.transition_to(OrderStatus.CONFIRMED)

    def test_cannot_revert_terminal_state(self):
        """Test that terminal states cannot be reverted."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.REJECTED)

        from backend.trading.state_machine import StateTransitionError

        with pytest.raises(StateTransitionError):
            state.transition_to(OrderStatus.CONFIRMED)

    def test_history_preserved_throughout(self):
        """Test that transition history is preserved."""
        state = OrderStateMachine.create("order_001")
        assert len(state.history) == 1

        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        assert len(state.history) == 2

        state = state.transition_to(OrderStatus.CONFIRMED)
        assert len(state.history) == 3

        state = state.transition_to(OrderStatus.SUBMITTED)
        assert len(state.history) == 4

        # Verify history order
        statuses = [s.status for s in state.history]
        expected = [
            OrderStatus.PROPOSED,
            OrderStatus.PENDING_CONFIRMATION,
            OrderStatus.CONFIRMED,
            OrderStatus.SUBMITTED,
        ]
        assert statuses == expected


class TestMemorySystemIntegration:
    """Test memory system integration with trade lifecycle."""

    @pytest.fixture
    async def memory_manager(self, tmp_path):
        manager = MemoryManager(memory_dir=tmp_path / ".woden-memory")
        await manager.initialize()
        yield manager
        await manager.shutdown()

    @pytest.mark.asyncio
    async def test_trade_journal_hash_chain(self, memory_manager):
        """Test that trade journal maintains hash chain."""
        entries = []
        for i in range(5):
            entry = TradeEntry(
                id=f"trade_{i:03d}",
                proposal_id=f"prop_{i:03d}",
                symbol="AAPL",
                side=OrderSide.BUY,
                quantity=100,
                entry_price=Decimal("150.00"),
                entered_at=datetime.utcnow(),
            )
            appended = await memory_manager.journal.append(entry)
            entries.append(appended)

        # Verify hash chain
        for i in range(1, len(entries)):
            assert entries[i].previous_hash == entries[i-1].entry_hash

        await memory_manager.journal.flush()

        # Verify chain integrity
        is_valid, errors = await memory_manager.journal.verify_chain_integrity()
        assert is_valid
        assert len(errors) == 0

    @pytest.mark.asyncio
    async def test_decision_logging(self, memory_manager):
        """Test decision logging during trade."""
        # Log entry decision
        decision_id = await memory_manager.log_decision(
            decision_type="entry",
            description="Entered AAPL long based on momentum signal",
            context={
                "symbol": "AAPL",
                "confidence": 0.78,
                "price": 150.00,
            },
            related_trade_id="trade_001",
        )

        assert decision_id.startswith("dec_")

        # Retrieve decision
        decisions = await memory_manager.get_recent_decisions(limit=10)
        assert len(decisions) >= 1
        assert decisions[0]["type"] == "entry"


class TestGuardrailsIntegration:
    """Test guardrails integration with trading."""

    @pytest.fixture
    def guardrails(self):
        return EvolutionGuardrails(GuardrailConfig())

    @pytest.mark.asyncio
    async def test_proposal_rate_limiting(self, guardrails):
        """Test that proposal rate is enforced."""
        # Make max proposals
        for _ in range(5):
            result = guardrails.check_proposal_rate()
            assert result.passed
            guardrails.record_proposal()

        # Next proposal should be blocked
        result = guardrails.check_proposal_rate()
        assert not result.passed

    @pytest.mark.asyncio
    async def test_drawdown_protection(self, guardrails):
        """Test drawdown protection triggers."""
        # Simulate 12% drawdown
        result = guardrails.check_drawdown(
            current_value=88000,
            peak_value=100000,
        )

        assert not result.passed
        assert any(v.guardrail == "max_drawdown_pct" for v in result.violations)

    @pytest.mark.asyncio
    async def test_rollback_recommendation(self, guardrails):
        """Test rollback recommendation on poor performance."""
        # Poor performance since change
        should_rollback = guardrails.should_rollback(
            performance_since_change_pct=-7.0
        )

        assert should_rollback
