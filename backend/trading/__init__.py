"""
Woden Trading Assistant - Trading Engine Package

This package provides the core trading functionality:
- state_machine: Order lifecycle state management
- proposal: Trade proposal generation and management
- confirmation: Confirmation flow handling
- execution: Order execution engine
- position_manager: Position tracking and stop monitoring
"""

from backend.trading.state_machine import (
    OrderState,
    OrderStateSnapshot,
    OrderStateMachine,
    StateTransitionError,
    VALID_TRANSITIONS,
)
from backend.trading.proposal import (
    ProposalBuilder,
    ProposalManager,
    ProposalError,
    ProposalValidationError,
    ProposalExpiredError,
)
from backend.trading.confirmation import (
    ConfirmationFlow,
    ConfirmationRequest,
    ConfirmationResult,
    ConfirmationMatcher,
    ConfirmationAction,
)
from backend.trading.execution import (
    ExecutionEngine,
    ExecutionResult,
    ExecutionError,
    OrderSubmissionError,
    PaperBroker,
)
from backend.trading.position_manager import (
    PositionManager,
    PositionError,
    PositionNotFoundError,
    StopTriggerEvent,
)

__all__ = [
    # State Machine
    "OrderState",
    "OrderStateSnapshot",
    "OrderStateMachine",
    "StateTransitionError",
    "VALID_TRANSITIONS",
    # Proposal
    "ProposalBuilder",
    "ProposalManager",
    "ProposalError",
    "ProposalValidationError",
    "ProposalExpiredError",
    # Confirmation
    "ConfirmationFlow",
    "ConfirmationRequest",
    "ConfirmationResult",
    "ConfirmationMatcher",
    "ConfirmationAction",
    # Execution
    "ExecutionEngine",
    "ExecutionResult",
    "ExecutionError",
    "OrderSubmissionError",
    "PaperBroker",
    # Position Manager
    "PositionManager",
    "PositionError",
    "PositionNotFoundError",
    "StopTriggerEvent",
]
