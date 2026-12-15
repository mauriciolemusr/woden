"""
Woden Trading Assistant - Order State Machine

Immutable state machine for order lifecycle management.
Transitions return new state copies - never mutates in place.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from enum import Enum

from backend.models.enums import OrderStatus


class StateTransitionError(Exception):
    """Raised when an invalid state transition is attempted."""

    def __init__(self, from_state: OrderStatus, to_state: OrderStatus, reason: str = ""):
        self.from_state = from_state
        self.to_state = to_state
        self.reason = reason
        message = f"Invalid transition from {from_state.value} to {to_state.value}"
        if reason:
            message += f": {reason}"
        super().__init__(message)


# Valid state transitions as a mapping
VALID_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PROPOSED: {
        OrderStatus.PENDING_CONFIRMATION,
        OrderStatus.CANCELLED,  # Can cancel before sending for confirmation
    },
    OrderStatus.PENDING_CONFIRMATION: {
        OrderStatus.CONFIRMED,
        OrderStatus.REJECTED,
        OrderStatus.EXPIRED,
    },
    OrderStatus.CONFIRMED: {
        OrderStatus.SUBMITTED,
        OrderStatus.CANCELLED,  # Can cancel after confirmation but before submission
    },
    OrderStatus.SUBMITTED: {
        OrderStatus.OPEN,
        OrderStatus.FILLED,  # Market orders can fill immediately
        OrderStatus.FAILED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.OPEN: {
        OrderStatus.FILLED,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.PARTIALLY_FILLED: {
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
    },
    # Terminal states - no transitions allowed
    OrderStatus.FILLED: set(),
    OrderStatus.CANCELLED: set(),
    OrderStatus.REJECTED: set(),
    OrderStatus.EXPIRED: set(),
    OrderStatus.FAILED: set(),
}


@dataclass(frozen=True)
class OrderStateSnapshot:
    """Immutable snapshot of order state."""

    status: OrderStatus
    timestamp: datetime = field(default_factory=datetime.utcnow)
    reason: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class OrderState:
    """
    Immutable order state with transition history.

    All state changes create new instances - the state is never mutated.
    """

    order_id: str
    current_status: OrderStatus
    history: tuple[OrderStateSnapshot, ...] = field(default_factory=tuple)
    created_at: datetime = field(default_factory=datetime.utcnow)

    def can_transition_to(self, new_status: OrderStatus) -> bool:
        """Check if transition to new_status is valid."""
        valid_next = VALID_TRANSITIONS.get(self.current_status, set())
        return new_status in valid_next

    def transition_to(
        self,
        new_status: OrderStatus,
        reason: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> "OrderState":
        """
        Transition to a new state, returning a new OrderState instance.

        Args:
            new_status: The target status
            reason: Optional reason for the transition
            metadata: Optional metadata to attach to the snapshot

        Returns:
            New OrderState instance with updated status

        Raises:
            StateTransitionError: If the transition is not valid
        """
        if not self.can_transition_to(new_status):
            raise StateTransitionError(
                self.current_status,
                new_status,
                f"Not a valid transition. Valid next states: {VALID_TRANSITIONS.get(self.current_status, set())}",
            )

        # Create new snapshot for history
        snapshot = OrderStateSnapshot(
            status=new_status,
            timestamp=datetime.utcnow(),
            reason=reason,
            metadata=metadata or {},
        )

        # Return new state with updated history
        return OrderState(
            order_id=self.order_id,
            current_status=new_status,
            history=self.history + (snapshot,),
            created_at=self.created_at,
        )

    def is_terminal(self) -> bool:
        """Check if current state is terminal (no further transitions)."""
        return len(VALID_TRANSITIONS.get(self.current_status, set())) == 0

    def is_active(self) -> bool:
        """Check if order is in an active (non-terminal) state."""
        return not self.is_terminal()

    def get_time_in_state(self) -> float:
        """Get time in current state in seconds."""
        if self.history:
            last_transition = self.history[-1].timestamp
        else:
            last_transition = self.created_at
        return (datetime.utcnow() - last_transition).total_seconds()


class OrderStateMachine:
    """
    State machine manager for order lifecycle.

    Provides utility methods for working with order states.
    """

    @staticmethod
    def create(order_id: str) -> OrderState:
        """Create a new order state in PROPOSED status."""
        initial_snapshot = OrderStateSnapshot(
            status=OrderStatus.PROPOSED,
            reason="Order created",
        )
        return OrderState(
            order_id=order_id,
            current_status=OrderStatus.PROPOSED,
            history=(initial_snapshot,),
        )

    @staticmethod
    def get_valid_transitions(status: OrderStatus) -> set[OrderStatus]:
        """Get valid next states for a given status."""
        return VALID_TRANSITIONS.get(status, set()).copy()

    @staticmethod
    def is_confirmable(state: OrderState) -> bool:
        """Check if order can be confirmed."""
        return state.current_status == OrderStatus.PENDING_CONFIRMATION

    @staticmethod
    def is_submittable(state: OrderState) -> bool:
        """Check if order can be submitted to broker."""
        return state.current_status == OrderStatus.CONFIRMED

    @staticmethod
    def is_cancellable(state: OrderState) -> bool:
        """Check if order can be cancelled."""
        return OrderStatus.CANCELLED in VALID_TRANSITIONS.get(state.current_status, set())

    @staticmethod
    def get_terminal_states() -> set[OrderStatus]:
        """Get all terminal states."""
        return {
            status
            for status, transitions in VALID_TRANSITIONS.items()
            if len(transitions) == 0
        }

    @staticmethod
    def get_active_states() -> set[OrderStatus]:
        """Get all active (non-terminal) states."""
        return {
            status
            for status, transitions in VALID_TRANSITIONS.items()
            if len(transitions) > 0
        }
