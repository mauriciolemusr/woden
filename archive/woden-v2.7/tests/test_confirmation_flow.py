"""
Woden Trading Assistant - Confirmation Flow Unit Tests

Tests for the confirmation flow in backend/trading/confirmation.py
"""

import pytest
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from backend.models.enums import ConfirmationStatus
from backend.trading.confirmation import (
    ConfirmationAction,
    ConfirmationRequest,
    ConfirmationResult,
    ConfirmationMatcher,
    ConfirmationFlow,
)


class TestConfirmationRequest:
    """Tests for ConfirmationRequest dataclass."""

    def test_create_request(self):
        """Test creating a confirmation request."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
        )
        assert request.proposal_id == "prop_001"
        assert request.symbol == "AAPL"
        assert request.quantity == 100
        assert request.status == ConfirmationStatus.PENDING

    def test_default_expiry(self):
        """Test default expiry is set to 10 minutes."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
        )
        # Default is 600 seconds (10 minutes)
        expected_expiry = request.created_at + timedelta(seconds=600)
        assert abs((request.expires_at - expected_expiry).total_seconds()) < 1

    def test_is_expired_false(self):
        """Test is_expired returns False for fresh request."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
        )
        assert not request.is_expired()

    def test_is_expired_true(self):
        """Test is_expired returns True for expired request."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
            expires_at=datetime.utcnow() - timedelta(seconds=1),
        )
        assert request.is_expired()

    def test_time_remaining_positive(self):
        """Test time_remaining returns positive for fresh request."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
        )
        assert request.time_remaining() > 0

    def test_time_remaining_zero_when_expired(self):
        """Test time_remaining returns 0 when expired."""
        request = ConfirmationRequest(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
            expires_at=datetime.utcnow() - timedelta(seconds=1),
        )
        assert request.time_remaining() == 0


class TestConfirmationMatcher:
    """Tests for ConfirmationMatcher."""

    def test_exact_confirm_keywords(self):
        """Test exact match of confirmation keywords."""
        confirm_words = ["yes", "y", "confirm", "ok", "okay", "approve", "proceed"]
        for word in confirm_words:
            result = ConfirmationMatcher.match(word)
            assert result == ConfirmationAction.CONFIRM, f"'{word}' should match CONFIRM"

    def test_exact_reject_keywords(self):
        """Test exact match of rejection keywords."""
        reject_words = ["no", "n", "reject", "cancel", "decline", "pass", "skip"]
        for word in reject_words:
            result = ConfirmationMatcher.match(word)
            assert result == ConfirmationAction.REJECT, f"'{word}' should match REJECT"

    def test_exact_modify_keywords(self):
        """Test exact match of modification keywords."""
        modify_words = ["modify", "change", "adjust", "update", "edit"]
        for word in modify_words:
            result = ConfirmationMatcher.match(word)
            assert result == ConfirmationAction.MODIFY, f"'{word}' should match MODIFY"

    def test_case_insensitivity(self):
        """Test that matching is case-insensitive."""
        assert ConfirmationMatcher.match("YES") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("Yes") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("NO") == ConfirmationAction.REJECT
        assert ConfirmationMatcher.match("Cancel") == ConfirmationAction.REJECT

    def test_whitespace_handling(self):
        """Test that whitespace is stripped."""
        assert ConfirmationMatcher.match("  yes  ") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("\tno\n") == ConfirmationAction.REJECT

    def test_partial_match_in_sentence(self):
        """Test partial matching within a sentence."""
        assert ConfirmationMatcher.match("yes please") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("I approve this trade") == ConfirmationAction.CONFIRM
        assert ConfirmationMatcher.match("no thanks") == ConfirmationAction.REJECT
        assert ConfirmationMatcher.match("please cancel") == ConfirmationAction.REJECT

    def test_empty_response(self):
        """Test empty response returns None."""
        assert ConfirmationMatcher.match("") is None
        assert ConfirmationMatcher.match("   ") is None

    def test_unknown_response(self):
        """Test unknown response returns None."""
        assert ConfirmationMatcher.match("maybe") is None
        assert ConfirmationMatcher.match("what?") is None
        assert ConfirmationMatcher.match("hmm let me think") is None

    def test_confidence_exact_match(self):
        """Test confidence is 1.0 for exact match."""
        assert ConfirmationMatcher.get_confidence("yes") == 1.0
        assert ConfirmationMatcher.get_confidence("no") == 1.0

    def test_confidence_partial_match(self):
        """Test confidence is 0.8 for partial match."""
        assert ConfirmationMatcher.get_confidence("yes please do it") == 0.8

    def test_confidence_no_match(self):
        """Test confidence is 0.0 for no match."""
        assert ConfirmationMatcher.get_confidence("maybe") == 0.0
        assert ConfirmationMatcher.get_confidence("") == 0.0


class TestConfirmationFlow:
    """Tests for ConfirmationFlow."""

    def test_create_request(self):
        """Test creating a confirmation request."""
        flow = ConfirmationFlow(timeout_seconds=60)
        request = flow.create_request(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
            price=150.00,
            confidence=0.78,
        )

        assert request.proposal_id == "prop_001"
        assert request.symbol == "AAPL"
        assert "prop_001" in flow._pending

    def test_get_pending(self):
        """Test getting a pending request."""
        flow = ConfirmationFlow()
        flow.create_request(
            proposal_id="prop_001",
            symbol="AAPL",
            side="BUY",
            quantity=100,
        )

        request = flow.get_pending("prop_001")
        assert request is not None
        assert request.proposal_id == "prop_001"

        assert flow.get_pending("nonexistent") is None

    def test_get_all_pending(self):
        """Test getting all pending requests."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)
        flow.create_request("prop_002", "NVDA", "SELL", 50)

        pending = flow.get_all_pending()
        assert len(pending) == 2

    @pytest.mark.asyncio
    async def test_process_confirm_response(self):
        """Test processing a confirmation response."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        result = await flow.process_response("prop_001", "yes")

        assert result.action == ConfirmationAction.CONFIRM
        assert result.success is True
        assert result.proposal_id == "prop_001"
        assert "prop_001" not in flow._pending

    @pytest.mark.asyncio
    async def test_process_reject_response(self):
        """Test processing a rejection response."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        result = await flow.process_response("prop_001", "no")

        assert result.action == ConfirmationAction.REJECT
        assert result.success is True
        assert "prop_001" not in flow._pending

    @pytest.mark.asyncio
    async def test_process_unknown_response(self):
        """Test processing an unknown response."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        result = await flow.process_response("prop_001", "maybe later")

        assert result.success is False
        assert "Could not understand" in result.reason
        # Should still be pending
        assert "prop_001" in flow._pending

    @pytest.mark.asyncio
    async def test_process_nonexistent_proposal(self):
        """Test processing response for nonexistent proposal."""
        flow = ConfirmationFlow()

        result = await flow.process_response("nonexistent", "yes")

        assert result.success is False
        assert "not found" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_process_expired_proposal(self):
        """Test processing response for expired proposal."""
        flow = ConfirmationFlow()
        request = flow.create_request("prop_001", "AAPL", "BUY", 100)
        # Manually expire
        request.expires_at = datetime.utcnow() - timedelta(seconds=1)

        result = await flow.process_response("prop_001", "yes")

        assert result.success is False
        assert "expired" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_confirm_with_callback(self):
        """Test confirm triggers callback."""
        callback_called = []

        async def on_confirmed(proposal_id):
            callback_called.append(proposal_id)

        flow = ConfirmationFlow(on_confirmed=on_confirmed)
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        await flow.confirm("prop_001")

        assert "prop_001" in callback_called

    @pytest.mark.asyncio
    async def test_reject_with_callback(self):
        """Test reject triggers callback."""
        callback_called = []

        async def on_rejected(proposal_id, reason):
            callback_called.append((proposal_id, reason))

        flow = ConfirmationFlow(on_rejected=on_rejected)
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        await flow.reject("prop_001", "User declined")

        assert ("prop_001", "User declined") in callback_called

    @pytest.mark.asyncio
    async def test_expire_with_callback(self):
        """Test expire triggers callback."""
        callback_called = []

        async def on_expired(proposal_id):
            callback_called.append(proposal_id)

        flow = ConfirmationFlow(on_expired=on_expired)
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        await flow.expire("prop_001")

        assert "prop_001" in callback_called

    @pytest.mark.asyncio
    async def test_cleanup(self):
        """Test cleanup clears all pending requests."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)
        flow.create_request("prop_002", "NVDA", "SELL", 50)

        await flow.cleanup()

        assert len(flow._pending) == 0
        assert len(flow._timeout_tasks) == 0

    @pytest.mark.asyncio
    async def test_response_time_tracking(self):
        """Test that response time is tracked."""
        flow = ConfirmationFlow()
        flow.create_request("prop_001", "AAPL", "BUY", 100)

        # Small delay
        await asyncio.sleep(0.1)

        result = await flow.process_response("prop_001", "yes")

        assert result.response_time_seconds is not None
        assert result.response_time_seconds >= 0.1

    @pytest.mark.asyncio
    async def test_timeout_task_cancelled_on_confirm(self):
        """Test that timeout task is cancelled when confirmed."""
        flow = ConfirmationFlow(timeout_seconds=10)
        flow.create_request("prop_001", "AAPL", "BUY", 100)
        await flow.start_timeout("prop_001")

        # Confirm before timeout
        await flow.confirm("prop_001")

        # Timeout task should be cancelled
        assert "prop_001" not in flow._timeout_tasks

    @pytest.mark.asyncio
    async def test_custom_timeout(self):
        """Test custom timeout per request."""
        flow = ConfirmationFlow(timeout_seconds=600)  # Default 10 min
        request = flow.create_request(
            "prop_001", "AAPL", "BUY", 100,
            timeout_seconds=30,  # Custom 30 sec
        )

        # Should expire in ~30 seconds, not 600
        assert request.time_remaining() <= 30


class TestConfirmationResult:
    """Tests for ConfirmationResult."""

    def test_create_result(self):
        """Test creating a confirmation result."""
        result = ConfirmationResult(
            proposal_id="prop_001",
            action=ConfirmationAction.CONFIRM,
            success=True,
        )
        assert result.proposal_id == "prop_001"
        assert result.action == ConfirmationAction.CONFIRM
        assert result.success is True

    def test_result_with_reason(self):
        """Test result with reason."""
        result = ConfirmationResult(
            proposal_id="prop_001",
            action=ConfirmationAction.REJECT,
            success=True,
            reason="User declined due to market conditions",
        )
        assert "market conditions" in result.reason

    def test_result_with_modifications(self):
        """Test result with modifications."""
        result = ConfirmationResult(
            proposal_id="prop_001",
            action=ConfirmationAction.MODIFY,
            success=True,
            modifications={"quantity": 50},
        )
        assert result.modifications["quantity"] == 50


class TestConfirmationAction:
    """Tests for ConfirmationAction enum."""

    def test_action_values(self):
        """Test action enum values."""
        assert ConfirmationAction.CONFIRM.value == "confirm"
        assert ConfirmationAction.REJECT.value == "reject"
        assert ConfirmationAction.MODIFY.value == "modify"

    def test_action_is_string_enum(self):
        """Test that action is a string enum."""
        assert isinstance(ConfirmationAction.CONFIRM, str)
        assert ConfirmationAction.CONFIRM == "confirm"
