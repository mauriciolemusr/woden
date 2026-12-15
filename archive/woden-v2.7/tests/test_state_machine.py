"""
Woden Trading Assistant - State Machine Unit Tests

Tests for the order lifecycle state machine in backend/trading/state_machine.py
"""

import pytest
from datetime import datetime

from backend.models.enums import OrderStatus
from backend.trading.state_machine import (
    OrderState,
    OrderStateSnapshot,
    OrderStateMachine,
    StateTransitionError,
    VALID_TRANSITIONS,
)


class TestOrderStateSnapshot:
    """Tests for OrderStateSnapshot dataclass."""

    def test_create_snapshot(self):
        """Test creating a state snapshot."""
        snapshot = OrderStateSnapshot(
            status=OrderStatus.PROPOSED,
            reason="Initial creation",
        )
        assert snapshot.status == OrderStatus.PROPOSED
        assert snapshot.reason == "Initial creation"
        assert isinstance(snapshot.timestamp, datetime)

    def test_snapshot_is_immutable(self):
        """Test that snapshots are frozen/immutable."""
        snapshot = OrderStateSnapshot(status=OrderStatus.PROPOSED)
        with pytest.raises(Exception):  # FrozenInstanceError
            snapshot.status = OrderStatus.CONFIRMED

    def test_snapshot_with_metadata(self):
        """Test snapshot with metadata."""
        snapshot = OrderStateSnapshot(
            status=OrderStatus.SUBMITTED,
            metadata={"broker_order_id": "12345"},
        )
        assert snapshot.metadata["broker_order_id"] == "12345"


class TestOrderState:
    """Tests for OrderState dataclass."""

    def test_create_order_state(self):
        """Test creating an order state."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        assert state.order_id == "order_001"
        assert state.current_status == OrderStatus.PROPOSED
        assert isinstance(state.created_at, datetime)

    def test_state_is_immutable(self):
        """Test that state is frozen/immutable."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        with pytest.raises(Exception):  # FrozenInstanceError
            state.current_status = OrderStatus.CONFIRMED

    def test_can_transition_to_valid_state(self):
        """Test can_transition_to for valid transitions."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        assert state.can_transition_to(OrderStatus.PENDING_CONFIRMATION)
        assert state.can_transition_to(OrderStatus.CANCELLED)

    def test_cannot_transition_to_invalid_state(self):
        """Test can_transition_to for invalid transitions."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        assert not state.can_transition_to(OrderStatus.FILLED)
        assert not state.can_transition_to(OrderStatus.OPEN)

    def test_transition_to_valid_state(self):
        """Test transitioning to a valid state."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        new_state = state.transition_to(
            OrderStatus.PENDING_CONFIRMATION,
            reason="User initiated confirmation",
        )

        # Original state unchanged
        assert state.current_status == OrderStatus.PROPOSED

        # New state has updated status
        assert new_state.current_status == OrderStatus.PENDING_CONFIRMATION
        assert new_state.order_id == "order_001"
        assert len(new_state.history) == 1

    def test_transition_to_invalid_state_raises(self):
        """Test that invalid transitions raise StateTransitionError."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        with pytest.raises(StateTransitionError) as exc_info:
            state.transition_to(OrderStatus.FILLED)

        assert exc_info.value.from_state == OrderStatus.PROPOSED
        assert exc_info.value.to_state == OrderStatus.FILLED

    def test_transition_preserves_history(self):
        """Test that transitions preserve history."""
        state = OrderStateMachine.create("order_001")

        # First transition
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        assert len(state.history) == 2  # Initial + transition

        # Second transition
        state = state.transition_to(OrderStatus.CONFIRMED)
        assert len(state.history) == 3

        # Third transition
        state = state.transition_to(OrderStatus.SUBMITTED)
        assert len(state.history) == 4

        # Verify history order
        assert state.history[-1].status == OrderStatus.SUBMITTED
        assert state.history[-2].status == OrderStatus.CONFIRMED

    def test_is_terminal_for_terminal_states(self):
        """Test is_terminal returns True for terminal states."""
        terminal_states = [
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.EXPIRED,
            OrderStatus.FAILED,
        ]
        for status in terminal_states:
            state = OrderState(order_id="test", current_status=status)
            assert state.is_terminal(), f"{status} should be terminal"

    def test_is_terminal_for_active_states(self):
        """Test is_terminal returns False for active states."""
        active_states = [
            OrderStatus.PROPOSED,
            OrderStatus.PENDING_CONFIRMATION,
            OrderStatus.CONFIRMED,
            OrderStatus.SUBMITTED,
            OrderStatus.OPEN,
            OrderStatus.PARTIALLY_FILLED,
        ]
        for status in active_states:
            state = OrderState(order_id="test", current_status=status)
            assert not state.is_terminal(), f"{status} should not be terminal"

    def test_is_active(self):
        """Test is_active is opposite of is_terminal."""
        state_active = OrderState(order_id="test", current_status=OrderStatus.OPEN)
        state_terminal = OrderState(order_id="test", current_status=OrderStatus.FILLED)

        assert state_active.is_active()
        assert not state_terminal.is_active()

    def test_get_time_in_state(self):
        """Test get_time_in_state returns positive value."""
        state = OrderState(
            order_id="order_001",
            current_status=OrderStatus.PROPOSED,
        )
        time_in_state = state.get_time_in_state()
        assert time_in_state >= 0


class TestOrderStateMachine:
    """Tests for OrderStateMachine helper class."""

    def test_create(self):
        """Test creating a new order state."""
        state = OrderStateMachine.create("order_001")

        assert state.order_id == "order_001"
        assert state.current_status == OrderStatus.PROPOSED
        assert len(state.history) == 1
        assert state.history[0].status == OrderStatus.PROPOSED
        assert state.history[0].reason == "Order created"

    def test_get_valid_transitions(self):
        """Test get_valid_transitions."""
        transitions = OrderStateMachine.get_valid_transitions(OrderStatus.PROPOSED)
        assert OrderStatus.PENDING_CONFIRMATION in transitions
        assert OrderStatus.CANCELLED in transitions
        assert OrderStatus.FILLED not in transitions

    def test_is_confirmable(self):
        """Test is_confirmable."""
        pending = OrderState(order_id="test", current_status=OrderStatus.PENDING_CONFIRMATION)
        proposed = OrderState(order_id="test", current_status=OrderStatus.PROPOSED)

        assert OrderStateMachine.is_confirmable(pending)
        assert not OrderStateMachine.is_confirmable(proposed)

    def test_is_submittable(self):
        """Test is_submittable."""
        confirmed = OrderState(order_id="test", current_status=OrderStatus.CONFIRMED)
        pending = OrderState(order_id="test", current_status=OrderStatus.PENDING_CONFIRMATION)

        assert OrderStateMachine.is_submittable(confirmed)
        assert not OrderStateMachine.is_submittable(pending)

    def test_is_cancellable(self):
        """Test is_cancellable for various states."""
        cancellable_states = [
            OrderStatus.PROPOSED,
            OrderStatus.CONFIRMED,
            OrderStatus.SUBMITTED,
            OrderStatus.OPEN,
            OrderStatus.PARTIALLY_FILLED,
        ]
        non_cancellable_states = [
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.EXPIRED,
            OrderStatus.FAILED,
        ]

        for status in cancellable_states:
            state = OrderState(order_id="test", current_status=status)
            assert OrderStateMachine.is_cancellable(state), f"{status} should be cancellable"

        for status in non_cancellable_states:
            state = OrderState(order_id="test", current_status=status)
            assert not OrderStateMachine.is_cancellable(state), f"{status} should not be cancellable"

    def test_get_terminal_states(self):
        """Test get_terminal_states."""
        terminal = OrderStateMachine.get_terminal_states()

        assert OrderStatus.FILLED in terminal
        assert OrderStatus.CANCELLED in terminal
        assert OrderStatus.REJECTED in terminal
        assert OrderStatus.EXPIRED in terminal
        assert OrderStatus.FAILED in terminal
        assert OrderStatus.OPEN not in terminal

    def test_get_active_states(self):
        """Test get_active_states."""
        active = OrderStateMachine.get_active_states()

        assert OrderStatus.PROPOSED in active
        assert OrderStatus.PENDING_CONFIRMATION in active
        assert OrderStatus.CONFIRMED in active
        assert OrderStatus.SUBMITTED in active
        assert OrderStatus.OPEN in active
        assert OrderStatus.PARTIALLY_FILLED in active
        assert OrderStatus.FILLED not in active


class TestStateTransitions:
    """Tests for the complete state transition graph."""

    def test_full_happy_path(self):
        """Test the full successful order lifecycle."""
        state = OrderStateMachine.create("order_001")
        assert state.current_status == OrderStatus.PROPOSED

        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        assert state.current_status == OrderStatus.PENDING_CONFIRMATION

        state = state.transition_to(OrderStatus.CONFIRMED)
        assert state.current_status == OrderStatus.CONFIRMED

        state = state.transition_to(OrderStatus.SUBMITTED)
        assert state.current_status == OrderStatus.SUBMITTED

        state = state.transition_to(OrderStatus.OPEN)
        assert state.current_status == OrderStatus.OPEN

        state = state.transition_to(OrderStatus.FILLED)
        assert state.current_status == OrderStatus.FILLED
        assert state.is_terminal()

    def test_rejection_path(self):
        """Test the rejection path."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.REJECTED, reason="User rejected")

        assert state.current_status == OrderStatus.REJECTED
        assert state.is_terminal()

    def test_expiry_path(self):
        """Test the expiry path."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.EXPIRED, reason="Timeout exceeded")

        assert state.current_status == OrderStatus.EXPIRED
        assert state.is_terminal()

    def test_cancellation_at_various_stages(self):
        """Test cancellation from various stages."""
        # Cancel from PROPOSED
        state = OrderStateMachine.create("order_001")
        cancelled = state.transition_to(OrderStatus.CANCELLED)
        assert cancelled.is_terminal()

        # Cancel from CONFIRMED
        state = OrderStateMachine.create("order_002")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.CONFIRMED)
        cancelled = state.transition_to(OrderStatus.CANCELLED)
        assert cancelled.is_terminal()

        # Cancel from OPEN
        state = OrderStateMachine.create("order_003")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.CONFIRMED)
        state = state.transition_to(OrderStatus.SUBMITTED)
        state = state.transition_to(OrderStatus.OPEN)
        cancelled = state.transition_to(OrderStatus.CANCELLED)
        assert cancelled.is_terminal()

    def test_partial_fill_path(self):
        """Test partial fill path."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.CONFIRMED)
        state = state.transition_to(OrderStatus.SUBMITTED)
        state = state.transition_to(OrderStatus.OPEN)
        state = state.transition_to(OrderStatus.PARTIALLY_FILLED)

        # Can still be filled
        state = state.transition_to(OrderStatus.FILLED)
        assert state.is_terminal()

    def test_market_order_immediate_fill(self):
        """Test market order that fills immediately after submission."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.CONFIRMED)
        state = state.transition_to(OrderStatus.SUBMITTED)
        # Market orders can fill directly from SUBMITTED
        state = state.transition_to(OrderStatus.FILLED)
        assert state.is_terminal()

    def test_failed_order(self):
        """Test order that fails during submission."""
        state = OrderStateMachine.create("order_001")
        state = state.transition_to(OrderStatus.PENDING_CONFIRMATION)
        state = state.transition_to(OrderStatus.CONFIRMED)
        state = state.transition_to(OrderStatus.SUBMITTED)
        state = state.transition_to(OrderStatus.FAILED, reason="Insufficient funds")

        assert state.current_status == OrderStatus.FAILED
        assert state.is_terminal()


class TestStateTransitionError:
    """Tests for StateTransitionError exception."""

    def test_error_message(self):
        """Test error message format."""
        error = StateTransitionError(
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            "Cannot cancel filled order",
        )
        assert "filled" in str(error).lower()
        assert "cancelled" in str(error).lower()
        assert error.from_state == OrderStatus.FILLED
        assert error.to_state == OrderStatus.CANCELLED

    def test_error_without_reason(self):
        """Test error without reason."""
        error = StateTransitionError(OrderStatus.FILLED, OrderStatus.OPEN)
        assert "filled" in str(error).lower()
        assert "open" in str(error).lower()


class TestValidTransitions:
    """Tests for VALID_TRANSITIONS mapping."""

    def test_all_statuses_have_entry(self):
        """Test that all statuses have an entry in VALID_TRANSITIONS."""
        for status in OrderStatus:
            assert status in VALID_TRANSITIONS, f"{status} not in VALID_TRANSITIONS"

    def test_no_transitions_from_terminal_states(self):
        """Test that terminal states have no transitions."""
        terminal_states = [
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.EXPIRED,
            OrderStatus.FAILED,
        ]
        for status in terminal_states:
            assert len(VALID_TRANSITIONS[status]) == 0, f"{status} should have no transitions"

    def test_no_self_transitions(self):
        """Test that no state can transition to itself."""
        for status, transitions in VALID_TRANSITIONS.items():
            assert status not in transitions, f"{status} can transition to itself"
