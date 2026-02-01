"""
Woden Trading Assistant - Utilities Package

This package provides utility functions:
- fuzzy_match: Fuzzy matching for user confirmations
- deduplication: Proposal deduplication
"""

from backend.utils.fuzzy_match import (
    fuzzy_match,
    is_confirmation,
    is_rejection,
    get_action,
    ConfirmAction,
    MatchResult,
)
from backend.utils.deduplication import (
    ProposalDeduplicator,
    ProposalFingerprint,
    DeduplicationResult,
    get_deduplicator,
    is_duplicate,
)
from backend.utils.encryption import (
    encrypt,
    decrypt,
    encrypt_if_sensitive,
    decrypt_if_sensitive,
    is_encryption_configured,
    EncryptionError,
)

__all__ = [
    # Fuzzy Match
    "fuzzy_match",
    "is_confirmation",
    "is_rejection",
    "get_action",
    "ConfirmAction",
    "MatchResult",
    # Deduplication
    "ProposalDeduplicator",
    "ProposalFingerprint",
    "DeduplicationResult",
    "get_deduplicator",
    "is_duplicate",
    # Encryption
    "encrypt",
    "decrypt",
    "encrypt_if_sensitive",
    "decrypt_if_sensitive",
    "is_encryption_configured",
    "EncryptionError",
]
