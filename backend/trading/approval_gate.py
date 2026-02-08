"""
Woden Trading Assistant - Approval Gate

Supervised mode gate: no trade executes without explicit user approval.
This is the v2 stub — in-memory proposals only. Full implementation
(DB persistence, WebSocket push, timeout expiry) comes in D4 task 4.3.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# Tools that require user approval before execution
GATED_TOOLS: set[str] = {"place_order"}


@dataclass
class Proposal:
    """An in-memory pending trade proposal awaiting user approval."""

    id: str
    tool_name: str
    tool_input: dict[str, Any]
    created_at: float
    status: str = "pending"  # pending | approved | rejected | expired


class ApprovalGate:
    """
    Supervised approval gate for trade execution.

    Every tool call passes through `requires_approval()`. If gated,
    `create_proposal()` stores the request in memory and returns a
    pending record — the agent loop emits an event and pauses.

    The user approves/rejects via the UI (D4) or WhatsApp (D5).
    """

    def __init__(self) -> None:
        self._proposals: dict[str, Proposal] = {}

    def requires_approval(self, tool_name: str) -> bool:
        """Check whether a tool call must go through the approval gate."""
        return tool_name in GATED_TOOLS

    def create_proposal(self, tool_name: str, tool_input: dict) -> dict:
        """
        Create an in-memory pending proposal.

        Returns a dict suitable for the agent's `pending_approval` response,
        matching the shape that agent.py and the frontend expect.
        """
        proposal_id = str(uuid.uuid4())
        proposal = Proposal(
            id=proposal_id,
            tool_name=tool_name,
            tool_input=tool_input,
            created_at=time.time(),
        )
        self._proposals[proposal_id] = proposal

        logger.info(
            f"Approval gate: created proposal {proposal_id} "
            f"for {tool_name}({tool_input})"
        )

        return {
            "status": "pending_approval",
            "proposal_id": proposal_id,
            "tool_name": tool_name,
            "order": tool_input,
            "message": _build_message(tool_input),
        }

    def get_pending_proposals(self) -> list[dict]:
        """Return all proposals still awaiting user decision."""
        return [
            {
                "proposal_id": p.id,
                "tool_name": p.tool_name,
                "order": p.tool_input,
                "created_at": p.created_at,
            }
            for p in self._proposals.values()
            if p.status == "pending"
        ]

    def approve(self, proposal_id: str) -> bool:
        """Mark a proposal as approved. Returns False if not found."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return False
        proposal.status = "approved"
        logger.info(f"Approval gate: proposal {proposal_id} approved")
        return True

    def reject(self, proposal_id: str) -> bool:
        """Mark a proposal as rejected. Returns False if not found."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            return False
        proposal.status = "rejected"
        logger.info(f"Approval gate: proposal {proposal_id} rejected")
        return True


def _build_message(tool_input: dict) -> str:
    """Build a human-readable summary from order input."""
    action = tool_input.get("action", "trade")
    quantity = tool_input.get("quantity", "?")
    ticker = tool_input.get("ticker", "???")
    order_type = tool_input.get("order_type", "market")
    limit_price = tool_input.get("limit_price")

    verb = "Buy" if action == "buy" else "Sell"
    price_str = f" @ ${limit_price}" if limit_price else ""
    return f"{verb} {quantity} shares of {ticker} ({order_type}{price_str})"
