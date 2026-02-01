"""
Woden Trading Assistant - Fuzzy Match for Confirmations

Handles fuzzy matching of user responses to confirmation actions.
Handles variations like "yes", "y", "confirm", "do it", etc.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Optional
import re


class ConfirmAction(str, Enum):
    """Possible confirmation actions."""
    CONFIRM = "confirm"
    REJECT = "reject"
    MODIFY = "modify"
    UNCLEAR = "unclear"


@dataclass
class MatchResult:
    """Result of fuzzy matching."""
    action: ConfirmAction
    confidence: float  # 0.0 to 1.0
    matched_keyword: Optional[str] = None
    original_input: str = ""


# Keywords with associated confidence weights
# Higher weight = more confident match
CONFIRM_KEYWORDS = {
    # Exact confirmations (high confidence)
    "yes": 1.0,
    "y": 0.95,
    "confirm": 1.0,
    "confirmed": 1.0,
    "do it": 1.0,
    "doit": 0.95,
    "execute": 1.0,
    "go": 0.9,
    "go ahead": 1.0,
    "proceed": 1.0,
    "approve": 1.0,
    "approved": 1.0,
    "accept": 1.0,
    "ok": 0.9,
    "okay": 0.9,
    "k": 0.8,
    "yep": 0.95,
    "yup": 0.95,
    "yeah": 0.9,
    "yea": 0.85,
    "affirmative": 1.0,
    "absolutely": 0.95,
    "definitely": 0.95,
    "sure": 0.9,
    "lets do it": 1.0,
    "let's do it": 1.0,
    "buy": 0.85,
    "sell": 0.85,
    "trade": 0.85,
    "make it happen": 0.95,
    "send it": 0.9,
    "fire": 0.85,
    "green light": 0.95,
    "thumbs up": 0.9,
    "👍": 0.95,
    "✅": 0.95,
    "lgtm": 0.9,
}

REJECT_KEYWORDS = {
    # Explicit rejections (high confidence)
    "no": 1.0,
    "n": 0.95,
    "reject": 1.0,
    "rejected": 1.0,
    "cancel": 1.0,
    "cancelled": 1.0,
    "stop": 0.9,
    "abort": 1.0,
    "decline": 1.0,
    "declined": 1.0,
    "deny": 1.0,
    "denied": 1.0,
    "nope": 0.95,
    "nah": 0.9,
    "negative": 1.0,
    "pass": 0.9,
    "skip": 0.9,
    "dont": 0.95,
    "don't": 0.95,
    "do not": 0.95,
    "never": 0.9,
    "no way": 1.0,
    "not now": 0.9,
    "hold off": 0.9,
    "wait": 0.8,
    "pause": 0.8,
    "👎": 0.95,
    "❌": 0.95,
    "🚫": 0.95,
}

MODIFY_KEYWORDS = {
    "modify": 1.0,
    "change": 0.9,
    "adjust": 0.95,
    "update": 0.85,
    "edit": 0.9,
    "different": 0.8,
    "less": 0.8,
    "more": 0.8,
    "lower": 0.8,
    "higher": 0.8,
    "reduce": 0.85,
    "increase": 0.85,
    "fewer": 0.8,
    "smaller": 0.8,
    "bigger": 0.8,
}


def normalize_text(text: str) -> str:
    """
    Normalize text for matching.

    - Lowercase
    - Remove extra whitespace
    - Remove punctuation except apostrophes
    """
    text = text.lower().strip()
    # Remove punctuation except apostrophes
    text = re.sub(r"[^\w\s'👍👎✅❌🚫]", " ", text)
    # Normalize whitespace
    text = " ".join(text.split())
    return text


def fuzzy_match(text: str) -> MatchResult:
    """
    Match user input to a confirmation action.

    Handles various phrasings like:
    - "yes", "y", "yeah", "yep"
    - "confirm", "do it", "execute"
    - "no", "n", "nope", "cancel"
    - "modify", "change", "adjust"

    Args:
        text: User input text

    Returns:
        MatchResult with action, confidence, and matched keyword
    """
    if not text:
        return MatchResult(
            action=ConfirmAction.UNCLEAR,
            confidence=0.0,
            original_input=text,
        )

    normalized = normalize_text(text)

    # Check for exact matches first
    result = _check_exact_match(normalized, text)
    if result:
        return result

    # Check for partial matches (keyword in text)
    result = _check_partial_match(normalized, text)
    if result:
        return result

    # Check for common patterns
    result = _check_patterns(normalized, text)
    if result:
        return result

    # No match found
    return MatchResult(
        action=ConfirmAction.UNCLEAR,
        confidence=0.0,
        original_input=text,
    )


def _check_exact_match(normalized: str, original: str) -> Optional[MatchResult]:
    """Check for exact keyword matches."""
    # Check confirm keywords
    if normalized in CONFIRM_KEYWORDS:
        return MatchResult(
            action=ConfirmAction.CONFIRM,
            confidence=CONFIRM_KEYWORDS[normalized],
            matched_keyword=normalized,
            original_input=original,
        )

    # Check reject keywords
    if normalized in REJECT_KEYWORDS:
        return MatchResult(
            action=ConfirmAction.REJECT,
            confidence=REJECT_KEYWORDS[normalized],
            matched_keyword=normalized,
            original_input=original,
        )

    # Check modify keywords
    if normalized in MODIFY_KEYWORDS:
        return MatchResult(
            action=ConfirmAction.MODIFY,
            confidence=MODIFY_KEYWORDS[normalized],
            matched_keyword=normalized,
            original_input=original,
        )

    return None


def _check_partial_match(normalized: str, original: str) -> Optional[MatchResult]:
    """Check for keywords appearing in text."""
    words = set(normalized.split())

    # Score each category
    confirm_score = 0.0
    confirm_keyword = None
    for keyword, weight in CONFIRM_KEYWORDS.items():
        if keyword in words or keyword in normalized:
            if weight > confirm_score:
                confirm_score = weight * 0.9  # Slight penalty for partial match
                confirm_keyword = keyword

    reject_score = 0.0
    reject_keyword = None
    for keyword, weight in REJECT_KEYWORDS.items():
        if keyword in words or keyword in normalized:
            if weight > reject_score:
                reject_score = weight * 0.9
                reject_keyword = keyword

    modify_score = 0.0
    modify_keyword = None
    for keyword, weight in MODIFY_KEYWORDS.items():
        if keyword in words or keyword in normalized:
            if weight > modify_score:
                modify_score = weight * 0.9
                modify_keyword = keyword

    # Return highest scoring category
    if confirm_score >= reject_score and confirm_score >= modify_score and confirm_score > 0:
        return MatchResult(
            action=ConfirmAction.CONFIRM,
            confidence=confirm_score,
            matched_keyword=confirm_keyword,
            original_input=original,
        )

    if reject_score >= confirm_score and reject_score >= modify_score and reject_score > 0:
        return MatchResult(
            action=ConfirmAction.REJECT,
            confidence=reject_score,
            matched_keyword=reject_keyword,
            original_input=original,
        )

    if modify_score > 0:
        return MatchResult(
            action=ConfirmAction.MODIFY,
            confidence=modify_score,
            matched_keyword=modify_keyword,
            original_input=original,
        )

    return None


def _check_patterns(normalized: str, original: str) -> Optional[MatchResult]:
    """Check for common response patterns."""
    # Pattern: starts with "yes" or "no"
    if normalized.startswith("yes"):
        return MatchResult(
            action=ConfirmAction.CONFIRM,
            confidence=0.85,
            matched_keyword="yes",
            original_input=original,
        )

    if normalized.startswith("no"):
        return MatchResult(
            action=ConfirmAction.REJECT,
            confidence=0.85,
            matched_keyword="no",
            original_input=original,
        )

    # Pattern: "i want to ..." or "please ..."
    confirm_patterns = [
        r"i want to (confirm|proceed|execute|buy|sell)",
        r"please (confirm|proceed|execute|buy|sell)",
        r"go for it",
        r"make the trade",
        r"place the order",
    ]

    for pattern in confirm_patterns:
        if re.search(pattern, normalized):
            return MatchResult(
                action=ConfirmAction.CONFIRM,
                confidence=0.8,
                matched_keyword=pattern,
                original_input=original,
            )

    reject_patterns = [
        r"i don'?t want",
        r"please (cancel|stop|abort)",
        r"forget it",
        r"never mind",
        r"not interested",
    ]

    for pattern in reject_patterns:
        if re.search(pattern, normalized):
            return MatchResult(
                action=ConfirmAction.REJECT,
                confidence=0.8,
                matched_keyword=pattern,
                original_input=original,
            )

    return None


def is_confirmation(text: str, threshold: float = 0.7) -> bool:
    """
    Quick check if text is a confirmation.

    Args:
        text: User input
        threshold: Minimum confidence threshold

    Returns:
        True if text is a confirmation above threshold
    """
    result = fuzzy_match(text)
    return result.action == ConfirmAction.CONFIRM and result.confidence >= threshold


def is_rejection(text: str, threshold: float = 0.7) -> bool:
    """
    Quick check if text is a rejection.

    Args:
        text: User input
        threshold: Minimum confidence threshold

    Returns:
        True if text is a rejection above threshold
    """
    result = fuzzy_match(text)
    return result.action == ConfirmAction.REJECT and result.confidence >= threshold


def get_action(text: str, threshold: float = 0.7) -> Optional[ConfirmAction]:
    """
    Get the action from text if confidence is above threshold.

    Args:
        text: User input
        threshold: Minimum confidence threshold

    Returns:
        ConfirmAction if confident, None otherwise
    """
    result = fuzzy_match(text)
    if result.confidence >= threshold:
        return result.action
    return None
