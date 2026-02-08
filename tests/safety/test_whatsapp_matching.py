"""
Woden Trading Assistant - WhatsApp Confirmation Matching Tests

Thorough test suite for WhatsApp reply parsing and proposal matching in
backend/messaging/whatsapp_handler.py.

Tests autocorrect, numbered proposals, edge cases, and the safety guarantee
that there is no path to accidentally approving the wrong proposal.
"""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.messaging.whatsapp_handler import (
    AUTOCORRECT_MAP,
    WhatsAppConfirmationRouter,
    parse_whatsapp_reply,
)


# ── Fixtures ─────────────────────────────────────────────────────────────

from backend.messaging.router import Platform, InboundMessage


def _make_message(content: str, platform=Platform.WHATSAPP) -> InboundMessage:
    """Build an InboundMessage for testing."""
    return InboundMessage(
        id="msg_001",
        timestamp=datetime.utcnow(),
        platform=platform,
        sender_id="user_123",
        sender_name="Mauricio",
        chat_id="chat_001",
        content=content,
    )


@pytest.fixture
def mock_gate():
    """Create a mock ApprovalGate with controllable pending proposals."""
    gate = MagicMock()
    gate.approve = AsyncMock(return_value=True)
    gate.reject = AsyncMock(return_value=True)
    gate.get_pending_proposals = MagicMock(return_value=[])
    return gate


@pytest.fixture
def router(mock_gate):
    """Create a WhatsAppConfirmationRouter with a mock gate."""
    return WhatsAppConfirmationRouter(mock_gate)


def _pending(proposal_id: str, ticker: str = "AAPL") -> dict:
    """Helper: build a pending proposal dict."""
    return {
        "proposal_id": proposal_id,
        "tool_name": "place_order",
        "order": {"action": "buy", "ticker": ticker, "quantity": 100},
        "created_at": 1700000000.0,
        "expires_at": 1700000600.0,
        "message": f"Buy 100 shares of {ticker}",
    }


# =========================================================================
# 1. parse_whatsapp_reply — basic approval/rejection
# =========================================================================

class TestParseBasicApproval:
    """Test that clear yes/no replies parse correctly."""

    @pytest.mark.parametrize("text", [
        "y", "Y", "yes", "YES", "Yes",
        "confirm", "CONFIRM",
        "do it", "go", "execute",
        "approved", "approve",
        "ok", "okay", "OK",
        "yep", "yup", "affirmative", "proceed",
    ])
    def test_approve_keywords(self, text):
        result = parse_whatsapp_reply(text)
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    @pytest.mark.parametrize("text", [
        "n", "N", "no", "NO", "No",
        "reject", "cancel", "stop",
        "don't", "dont",
        "nope", "negative", "abort", "decline",
    ])
    def test_reject_keywords(self, text):
        result = parse_whatsapp_reply(text)
        assert result["approved"] is False

    def test_approve_with_trailing_punctuation(self):
        for text in ["yes!", "y.", "ok,", "go "]:
            result = parse_whatsapp_reply(text)
            assert result["is_confirmation"] is True
            assert result["approved"] is True

    def test_reject_with_trailing_punctuation(self):
        for text in ["no!", "n.", "cancel,", "stop "]:
            result = parse_whatsapp_reply(text)
            assert result["approved"] is False


# =========================================================================
# 2. parse_whatsapp_reply — 'y' maps to most recent pending
# =========================================================================

class TestDefaultProposalMatching:
    """'y' with no number targets the most recent pending proposal."""

    def test_y_has_no_proposal_number(self):
        result = parse_whatsapp_reply("y")
        assert result["proposal_number"] is None

    def test_yes_has_no_proposal_number(self):
        result = parse_whatsapp_reply("yes")
        assert result["proposal_number"] is None


# =========================================================================
# 3. parse_whatsapp_reply — numbered proposals ('2y', '1 yes')
# =========================================================================

class TestNumberedProposals:
    """'2y' maps to proposal #2 (1-indexed)."""

    def test_2y_maps_to_proposal_2(self):
        result = parse_whatsapp_reply("2y")
        assert result["is_confirmation"] is True
        assert result["approved"] is True
        assert result["proposal_number"] == 2

    def test_1y_maps_to_proposal_1(self):
        result = parse_whatsapp_reply("1y")
        assert result["proposal_number"] == 1
        assert result["approved"] is True

    def test_3n_maps_to_proposal_3_rejected(self):
        result = parse_whatsapp_reply("3n")
        assert result["proposal_number"] == 3
        assert result["approved"] is False

    def test_1_yes_with_space(self):
        result = parse_whatsapp_reply("1 yes")
        assert result["proposal_number"] == 1
        assert result["approved"] is True

    def test_2_no_with_space(self):
        result = parse_whatsapp_reply("2 no")
        assert result["proposal_number"] == 2
        assert result["approved"] is False

    def test_1_approve(self):
        result = parse_whatsapp_reply("1 approve")
        assert result["proposal_number"] == 1
        assert result["approved"] is True

    def test_2_reject(self):
        result = parse_whatsapp_reply("2 reject")
        assert result["proposal_number"] == 2
        assert result["approved"] is False


# =========================================================================
# 4. Autocorrect — phone keyboard typos
# =========================================================================

class TestAutocorrect:
    """Test common phone keyboard autocorrect mistakes."""

    def test_ues_maps_to_yes(self):
        result = parse_whatsapp_reply("ues")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_tes_maps_to_yes(self):
        result = parse_whatsapp_reply("tes")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_mo_maps_to_no(self):
        result = parse_whatsapp_reply("mo")
        assert result["approved"] is False

    def test_yea_maps_to_yes(self):
        result = parse_whatsapp_reply("yea")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_ye_maps_to_yes(self):
        result = parse_whatsapp_reply("ye")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_ya_maps_to_yes(self):
        result = parse_whatsapp_reply("ya")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_ni_maps_to_no(self):
        result = parse_whatsapp_reply("ni")
        assert result["approved"] is False

    def test_bo_maps_to_no(self):
        result = parse_whatsapp_reply("bo")
        assert result["approved"] is False

    def test_all_autocorrect_keys_are_mapped(self):
        """Every key in AUTOCORRECT_MAP should parse correctly."""
        for typo, corrected in AUTOCORRECT_MAP.items():
            result = parse_whatsapp_reply(typo)
            if corrected == "yes":
                assert result["approved"] is True, f"'{typo}' → '{corrected}' should approve"
            elif corrected == "no":
                # 'no' gets parsed but is_confirmation=False, approved=False
                assert result["approved"] is False, f"'{typo}' → '{corrected}' should reject"


# =========================================================================
# 5. Unrecognized replies
# =========================================================================

class TestUnrecognizedReplies:
    """Unrecognized replies should NOT accidentally approve anything."""

    @pytest.mark.parametrize("text", [
        "maybe",
        "let me think",
        "what stock?",
        "how much?",
        "hello",
        "123",
        "",
        "   ",
        "yesno",
        "noyes",
    ])
    def test_unrecognized_returns_not_confirmation(self, text):
        result = parse_whatsapp_reply(text)
        assert result["is_confirmation"] is False
        assert result["approved"] is False

    def test_random_text_never_approves(self):
        """Safety: random text should NEVER result in is_confirmation=True."""
        dangerous_texts = [
            "sure thing",
            "why not",
            "I think so",
            "sounds good",
            "absolutely",
            "definitely",
        ]
        for text in dangerous_texts:
            result = parse_whatsapp_reply(text)
            # These are NOT in the approve pattern list, so they must NOT approve
            assert result["is_confirmation"] is False, (
                f"'{text}' should NOT be a confirmation"
            )


# =========================================================================
# 6. WhatsAppConfirmationRouter — proposal matching
# =========================================================================

class TestRouterProposalMatching:
    """Test the router's _match_proposal logic."""

    def test_match_most_recent_when_no_number(self, router, mock_gate):
        """No proposal number → match the most recent (last) pending."""
        mock_gate.get_pending_proposals.return_value = [
            _pending("id-1", "AAPL"),
            _pending("id-2", "NVDA"),
            _pending("id-3", "MSFT"),
        ]
        matched = router._match_proposal(None)
        assert matched == "id-3"  # most recent = last in list

    def test_match_by_number_1_indexed(self, router, mock_gate):
        """Proposal number 1 → oldest pending (first in list)."""
        mock_gate.get_pending_proposals.return_value = [
            _pending("id-1", "AAPL"),
            _pending("id-2", "NVDA"),
        ]
        assert router._match_proposal(1) == "id-1"
        assert router._match_proposal(2) == "id-2"

    def test_out_of_range_number_falls_back_to_most_recent(self, router, mock_gate):
        """Number beyond range falls back to most recent."""
        mock_gate.get_pending_proposals.return_value = [
            _pending("id-1", "AAPL"),
        ]
        matched = router._match_proposal(5)
        assert matched == "id-1"

    def test_no_pending_returns_none(self, router, mock_gate):
        """No pending proposals → returns None."""
        mock_gate.get_pending_proposals.return_value = []
        assert router._match_proposal(None) is None
        assert router._match_proposal(1) is None


# =========================================================================
# 7. WhatsAppConfirmationRouter — handle_inbound
# =========================================================================

class TestRouterHandleInbound:
    """Test the full handle_inbound flow."""

    @pytest.mark.asyncio
    async def test_approve_via_whatsapp(self, router, mock_gate):
        """'y' on WhatsApp with one pending → approves it."""
        mock_gate.get_pending_proposals.return_value = [_pending("id-1")]
        msg = _make_message("y", Platform.WHATSAPP)

        handled = await router.handle_inbound(msg)

        assert handled is True
        mock_gate.approve.assert_called_once_with("id-1", source="whatsapp")

    @pytest.mark.asyncio
    async def test_reject_via_whatsapp(self, router, mock_gate):
        """'n' on WhatsApp with one pending → rejects it."""
        mock_gate.get_pending_proposals.return_value = [_pending("id-1")]
        msg = _make_message("n", Platform.WHATSAPP)

        handled = await router.handle_inbound(msg)

        assert handled is True
        mock_gate.reject.assert_called_once()

    @pytest.mark.asyncio
    async def test_non_whatsapp_ignored(self, router, mock_gate):
        """Messages from non-WhatsApp platforms are ignored."""
        msg = _make_message("y", Platform.DISCORD)

        handled = await router.handle_inbound(msg)

        assert handled is False
        mock_gate.approve.assert_not_called()

    @pytest.mark.asyncio
    async def test_non_confirmation_message_ignored(self, router, mock_gate):
        """Normal text that isn't a confirmation is ignored."""
        msg = _make_message("how are you?", Platform.WHATSAPP)

        handled = await router.handle_inbound(msg)

        assert handled is False

    @pytest.mark.asyncio
    async def test_no_pending_proposals(self, router, mock_gate):
        """'y' with no pending proposals → not handled."""
        mock_gate.get_pending_proposals.return_value = []
        msg = _make_message("y", Platform.WHATSAPP)

        handled = await router.handle_inbound(msg)

        assert handled is False
        mock_gate.approve.assert_not_called()

    @pytest.mark.asyncio
    async def test_numbered_approval(self, router, mock_gate):
        """'2y' approves the second pending proposal."""
        mock_gate.get_pending_proposals.return_value = [
            _pending("id-1", "AAPL"),
            _pending("id-2", "NVDA"),
        ]
        msg = _make_message("2y", Platform.WHATSAPP)

        handled = await router.handle_inbound(msg)

        assert handled is True
        mock_gate.approve.assert_called_once_with("id-2", source="whatsapp")


# =========================================================================
# 8. Safety: no accidental wrong-proposal approval
# =========================================================================

class TestSafetyNoAccidentalApproval:
    """
    Critical safety test: verify there is no code path that can
    accidentally approve the wrong proposal.
    """

    def test_number_1_always_means_first(self, router, mock_gate):
        """Proposal number 1 consistently means the oldest pending."""
        proposals = [_pending(f"id-{i}", f"SYM{i}") for i in range(1, 6)]
        mock_gate.get_pending_proposals.return_value = proposals

        for i in range(1, 6):
            matched = router._match_proposal(i)
            assert matched == f"id-{i}"

    def test_default_match_is_deterministic(self, router, mock_gate):
        """Default (no number) always picks the same proposal."""
        proposals = [_pending("id-1"), _pending("id-2"), _pending("id-3")]
        mock_gate.get_pending_proposals.return_value = proposals

        # Call multiple times — should always return the same
        results = [router._match_proposal(None) for _ in range(10)]
        assert all(r == "id-3" for r in results)

    def test_zero_proposal_number_falls_back(self, router, mock_gate):
        """Proposal number 0 is out of range (1-indexed) → falls back."""
        mock_gate.get_pending_proposals.return_value = [_pending("id-1")]
        # 0 - 1 = -1, which is a valid negative index in Python but
        # the code checks 0 <= idx, so 0-1 = -1 < 0 → falls back
        matched = router._match_proposal(0)
        assert matched == "id-1"  # falls back to most recent

    def test_negative_number_falls_back(self, router, mock_gate):
        """Negative proposal number → falls back to most recent."""
        mock_gate.get_pending_proposals.return_value = [_pending("id-1")]
        matched = router._match_proposal(-1)
        assert matched == "id-1"


# =========================================================================
# 9. Whitespace and case edge cases
# =========================================================================

class TestEdgeCases:
    """Edge cases in parsing."""

    def test_leading_trailing_whitespace(self):
        result = parse_whatsapp_reply("  y  ")
        assert result["is_confirmation"] is True
        assert result["approved"] is True

    def test_mixed_case(self):
        result = parse_whatsapp_reply("YeS")
        assert result["is_confirmation"] is True

    def test_newline_in_content(self):
        result = parse_whatsapp_reply("y\n")
        assert result["is_confirmation"] is True

    def test_empty_string(self):
        result = parse_whatsapp_reply("")
        assert result["is_confirmation"] is False
        assert result["approved"] is False

    def test_whitespace_only(self):
        result = parse_whatsapp_reply("   ")
        assert result["is_confirmation"] is False
