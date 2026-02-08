"""
Woden Trading Assistant - Financial Safety Tests: Approval Gate

Thorough test suite for the supervised approval gate in
backend/trading/approval_gate.py.

Tests timeouts, concurrent approval, proposal lifecycle, and expiry.
This is real money code — every edge case matters.
"""

import asyncio
import time
from unittest.mock import AsyncMock, patch

import pytest

from backend.trading.approval_gate import (
    ApprovalGate,
    Proposal,
    GATED_TOOLS,
    _build_message,
)


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture
def gate() -> ApprovalGate:
    """Create a fresh ApprovalGate with no callbacks."""
    return ApprovalGate()


@pytest.fixture
def gate_with_broadcast() -> tuple[ApprovalGate, AsyncMock]:
    """Create an ApprovalGate with a mock WebSocket broadcast."""
    broadcast = AsyncMock()
    g = ApprovalGate(websocket_broadcast=broadcast)
    return g, broadcast


@pytest.fixture
def gate_with_whatsapp() -> tuple[ApprovalGate, AsyncMock]:
    """Create an ApprovalGate with a mock WhatsApp forward callback."""
    wa_forward = AsyncMock()
    g = ApprovalGate(whatsapp_forward=wa_forward)
    return g, wa_forward


SAMPLE_ORDER = {
    "action": "buy",
    "ticker": "AAPL",
    "quantity": 100,
    "order_type": "market",
}


# =========================================================================
# 1. Tool gating
# =========================================================================

class TestToolGating:
    """Tests for requires_approval()."""

    def test_place_order_requires_approval(self, gate):
        assert gate.requires_approval("place_order") is True

    def test_non_gated_tools_pass_through(self, gate):
        assert gate.requires_approval("get_quote") is False
        assert gate.requires_approval("analyze_market") is False
        assert gate.requires_approval("list_positions") is False

    def test_gated_tools_set_contains_place_order(self):
        assert "place_order" in GATED_TOOLS


# =========================================================================
# 2. Proposal creation
# =========================================================================

class TestProposalCreation:

    @pytest.mark.asyncio
    async def test_create_proposal_returns_pending(self, gate):
        """create_proposal returns a dict with status=pending_approval."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        assert result["status"] == "pending_approval"
        assert "proposal_id" in result
        assert result["tool_name"] == "place_order"

    @pytest.mark.asyncio
    async def test_create_proposal_stores_internally(self, gate):
        """Proposal is stored in the gate's internal dict."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]
        proposal = gate.get_proposal(pid)
        assert proposal is not None
        assert proposal.status == "pending"
        assert proposal.tool_name == "place_order"

    @pytest.mark.asyncio
    async def test_create_proposal_includes_event(self, gate):
        """Result contains an asyncio.Event for awaiting resolution."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        assert "_event" in result
        assert isinstance(result["_event"], asyncio.Event)

    @pytest.mark.asyncio
    async def test_create_proposal_broadcasts(self, gate_with_broadcast):
        """Proposal creation emits approval_required via WebSocket."""
        gate, broadcast = gate_with_broadcast
        await gate.create_proposal("place_order", SAMPLE_ORDER)
        broadcast.assert_called_once()
        event_name = broadcast.call_args[0][0]
        assert event_name == "approval_required"

    @pytest.mark.asyncio
    async def test_proposal_has_expiry(self, gate):
        """Proposal has an expiry timestamp in the future."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]
        proposal = gate.get_proposal(pid)
        assert proposal.expires_at > time.time()


# =========================================================================
# 3. Approval
# =========================================================================

class TestApproval:

    @pytest.mark.asyncio
    async def test_approve_pending_proposal(self, gate):
        """Approving a pending proposal sets status to approved."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        success = await gate.approve(pid, source="ui")

        assert success is True
        proposal = gate.get_proposal(pid)
        assert proposal.status == "approved"
        assert proposal.approved_by == "ui"
        assert proposal.approved_at is not None

    @pytest.mark.asyncio
    async def test_approve_sets_event(self, gate):
        """Approving sets the asyncio.Event so waiters unblock."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]
        event = result["_event"]

        assert not event.is_set()
        await gate.approve(pid)
        assert event.is_set()

    @pytest.mark.asyncio
    async def test_approve_nonexistent_returns_false(self, gate):
        """Approving a nonexistent proposal returns False."""
        success = await gate.approve("nonexistent-id")
        assert success is False

    @pytest.mark.asyncio
    async def test_approve_already_approved_returns_false(self, gate):
        """Approving the same proposal twice → second attempt returns False."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        first = await gate.approve(pid)
        second = await gate.approve(pid)

        assert first is True
        assert second is False

    @pytest.mark.asyncio
    async def test_approve_expired_returns_false(self, gate):
        """Cannot approve an expired proposal."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        # Manually expire
        proposal = gate.get_proposal(pid)
        proposal.status = "expired"
        proposal._resolved.set()

        success = await gate.approve(pid)
        assert success is False

    @pytest.mark.asyncio
    async def test_approve_via_whatsapp(self, gate):
        """Approval source can be 'whatsapp'."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        success = await gate.approve(pid, source="whatsapp")
        assert success is True
        assert gate.get_proposal(pid).approved_by == "whatsapp"


# =========================================================================
# 4. Rejection
# =========================================================================

class TestRejection:

    @pytest.mark.asyncio
    async def test_reject_pending_proposal(self, gate):
        """Rejecting a pending proposal sets status to rejected."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        success = await gate.reject(pid, reason="Too risky")
        assert success is True
        proposal = gate.get_proposal(pid)
        assert proposal.status == "rejected"
        assert proposal.rejection_reason == "Too risky"

    @pytest.mark.asyncio
    async def test_reject_sets_event(self, gate):
        """Rejecting sets the asyncio.Event."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        event = result["_event"]
        pid = result["proposal_id"]

        await gate.reject(pid)
        assert event.is_set()

    @pytest.mark.asyncio
    async def test_reject_already_rejected_returns_false(self, gate):
        """Rejecting the same proposal twice → second returns False."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        first = await gate.reject(pid)
        second = await gate.reject(pid)
        assert first is True
        assert second is False

    @pytest.mark.asyncio
    async def test_reject_after_approve_returns_false(self, gate):
        """Cannot reject an already-approved proposal."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        await gate.approve(pid)
        success = await gate.reject(pid)
        assert success is False


# =========================================================================
# 5. Concurrent approval (the critical safety test)
# =========================================================================

class TestConcurrentApproval:
    """Ensure two concurrent approve calls don't double-approve."""

    @pytest.mark.asyncio
    async def test_concurrent_approve_only_one_succeeds(self, gate):
        """Fire two approve() calls concurrently — only one returns True."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        results = await asyncio.gather(
            gate.approve(pid, source="ui"),
            gate.approve(pid, source="whatsapp"),
        )

        # Exactly one should succeed
        assert results.count(True) == 1
        assert results.count(False) == 1

    @pytest.mark.asyncio
    async def test_concurrent_approve_reject(self, gate):
        """Fire approve + reject concurrently — only one should succeed."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        results = await asyncio.gather(
            gate.approve(pid, source="ui"),
            gate.reject(pid, reason="Changed mind", source="whatsapp"),
        )

        assert results.count(True) == 1
        assert results.count(False) == 1

        proposal = gate.get_proposal(pid)
        assert proposal.status in ("approved", "rejected")


# =========================================================================
# 6. Timeout / expiry
# =========================================================================

class TestTimeout:

    @pytest.mark.asyncio
    async def test_proposal_expires_after_timeout(self, gate):
        """Proposal should expire after the configured timeout."""
        # Patch timeout to 0.1 seconds for fast test
        with patch("backend.trading.approval_gate.TRADE_APPROVAL_TIMEOUT_MINUTES", 0):
            result = await gate.create_proposal("place_order", SAMPLE_ORDER)
            pid = result["proposal_id"]

            # Manually set expiry to now
            proposal = gate.get_proposal(pid)
            proposal.expires_at = time.time()

            # Give the timeout watcher a moment to fire
            await asyncio.sleep(0.15)

            assert proposal.status == "expired"
            assert proposal._resolved.is_set()

    @pytest.mark.asyncio
    async def test_expired_proposal_cannot_be_approved(self, gate):
        """Once expired, approval should fail."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        # Force expire
        await gate._expire(pid)

        success = await gate.approve(pid)
        assert success is False

    @pytest.mark.asyncio
    async def test_expired_proposal_cannot_be_rejected(self, gate):
        """Once expired, rejection should fail."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        await gate._expire(pid)

        success = await gate.reject(pid)
        assert success is False

    @pytest.mark.asyncio
    async def test_wait_for_resolution_returns_expired(self, gate):
        """wait_for_resolution returns expired status after timeout."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        # Force expire
        await gate._expire(pid)

        resolution = await gate.wait_for_resolution(pid, timeout=1.0)
        assert resolution["status"] == "expired"

    @pytest.mark.asyncio
    async def test_wait_for_resolution_returns_approved(self, gate):
        """wait_for_resolution returns approved when user approves."""
        result = await gate.create_proposal("place_order", SAMPLE_ORDER)
        pid = result["proposal_id"]

        # Approve in background
        async def approve_soon():
            await asyncio.sleep(0.05)
            await gate.approve(pid)

        asyncio.create_task(approve_soon())
        resolution = await gate.wait_for_resolution(pid, timeout=2.0)
        assert resolution["status"] == "approved"

    @pytest.mark.asyncio
    async def test_wait_for_not_found(self, gate):
        """wait_for_resolution with unknown ID returns not_found."""
        resolution = await gate.wait_for_resolution("fake-id", timeout=0.1)
        assert resolution["status"] == "not_found"


# =========================================================================
# 7. Query helpers
# =========================================================================

class TestQueryHelpers:

    @pytest.mark.asyncio
    async def test_get_pending_proposals(self, gate):
        """get_pending_proposals returns only pending proposals."""
        r1 = await gate.create_proposal("place_order", SAMPLE_ORDER)
        r2 = await gate.create_proposal("place_order", {**SAMPLE_ORDER, "ticker": "NVDA"})

        pending = gate.get_pending_proposals()
        assert len(pending) == 2

        # Approve one
        await gate.approve(r1["proposal_id"])
        pending = gate.get_pending_proposals()
        assert len(pending) == 1
        assert pending[0]["proposal_id"] == r2["proposal_id"]

    @pytest.mark.asyncio
    async def test_get_pending_empty(self, gate):
        """No proposals → empty list."""
        assert gate.get_pending_proposals() == []

    @pytest.mark.asyncio
    async def test_get_proposal_returns_none_for_unknown(self, gate):
        assert gate.get_proposal("nonexistent") is None


# =========================================================================
# 8. WhatsApp forwarding
# =========================================================================

class TestWhatsAppForwarding:

    @pytest.mark.asyncio
    async def test_whatsapp_forward_cancelled_on_approve(self, gate_with_whatsapp):
        """WhatsApp forward timer is cancelled when UI approves first."""
        gate, wa_forward = gate_with_whatsapp

        with patch("backend.trading.approval_gate.WHATSAPP_FORWARD_DELAY_MINUTES", 100):
            result = await gate.create_proposal("place_order", SAMPLE_ORDER)
            pid = result["proposal_id"]

            proposal = gate.get_proposal(pid)
            assert proposal._whatsapp_timer is not None

            # Approve before WhatsApp timer fires
            await gate.approve(pid)

            # Give the event loop a tick so cancellation propagates
            await asyncio.sleep(0.01)

            # Timer should have been cancelled or done
            assert proposal._whatsapp_timer.done()

    @pytest.mark.asyncio
    async def test_set_whatsapp_forward_late(self, gate):
        """WhatsApp forward can be wired after construction."""
        callback = AsyncMock()
        gate.set_whatsapp_forward(callback)
        assert gate._whatsapp_forward is callback


# =========================================================================
# 9. Message building
# =========================================================================

class TestBuildMessage:
    """Tests for the _build_message helper."""

    def test_buy_message(self):
        msg = _build_message({
            "action": "buy",
            "ticker": "AAPL",
            "quantity": 100,
            "order_type": "market",
        })
        assert "Buy" in msg
        assert "100" in msg
        assert "AAPL" in msg

    def test_sell_message(self):
        msg = _build_message({
            "action": "sell",
            "ticker": "NVDA",
            "quantity": 50,
            "order_type": "limit",
            "limit_price": 900,
        })
        assert "Sell" in msg
        assert "50" in msg
        assert "NVDA" in msg
        assert "900" in msg

    def test_missing_fields_use_defaults(self):
        msg = _build_message({})
        # Should not crash
        assert isinstance(msg, str)
