"""
Woden Trading Assistant - Proposal Deduplication

Prevents duplicate trade proposals within a configurable time window.
Default: 60 minute window per symbol.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional
import hashlib
import logging


logger = logging.getLogger(__name__)


@dataclass
class ProposalFingerprint:
    """Fingerprint of a proposal for deduplication."""
    symbol: str
    side: str  # "buy" or "sell"
    order_type: str
    quantity: int
    limit_price: Optional[float] = None
    fingerprint_hash: str = ""
    created_at: datetime = field(default_factory=datetime.utcnow)
    proposal_id: str = ""

    def __post_init__(self):
        if not self.fingerprint_hash:
            self.fingerprint_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        """Compute hash for this fingerprint."""
        data = f"{self.symbol}:{self.side}:{self.order_type}:{self.quantity}"
        if self.limit_price is not None:
            data += f":{self.limit_price}"
        return hashlib.sha256(data.encode()).hexdigest()[:16]


@dataclass
class DeduplicationResult:
    """Result of deduplication check."""
    is_duplicate: bool
    existing_proposal_id: Optional[str] = None
    existing_fingerprint: Optional[ProposalFingerprint] = None
    time_since_original: Optional[float] = None  # seconds
    reason: Optional[str] = None


class ProposalDeduplicator:
    """
    Deduplicates trade proposals within a time window.

    Features:
    - Configurable dedup window (default 60 minutes)
    - Per-symbol tracking
    - Fingerprint-based matching
    - Automatic cleanup of expired entries
    """

    def __init__(
        self,
        window_minutes: int = 60,
        cleanup_interval_minutes: int = 15,
    ):
        """
        Initialize the deduplicator.

        Args:
            window_minutes: Deduplication window in minutes
            cleanup_interval_minutes: How often to clean up expired entries
        """
        self._window = timedelta(minutes=window_minutes)
        self._cleanup_interval = timedelta(minutes=cleanup_interval_minutes)
        self._last_cleanup = datetime.utcnow()

        # Track fingerprints by symbol for efficient lookup
        self._fingerprints_by_symbol: dict[str, list[ProposalFingerprint]] = {}

        # Track all fingerprints by hash for exact match lookup
        self._fingerprints_by_hash: dict[str, ProposalFingerprint] = {}

    @property
    def window_minutes(self) -> int:
        """Get deduplication window in minutes."""
        return int(self._window.total_seconds() / 60)

    def check(
        self,
        symbol: str,
        side: str,
        order_type: str,
        quantity: int,
        limit_price: Optional[float] = None,
    ) -> DeduplicationResult:
        """
        Check if a proposal is a duplicate.

        Args:
            symbol: Trading symbol
            side: "buy" or "sell"
            order_type: Order type
            quantity: Number of shares
            limit_price: Limit price (optional)

        Returns:
            DeduplicationResult indicating if duplicate
        """
        # Maybe cleanup old entries
        self._maybe_cleanup()

        # Create fingerprint for the new proposal
        new_fp = ProposalFingerprint(
            symbol=symbol.upper(),
            side=side.lower(),
            order_type=order_type.lower(),
            quantity=quantity,
            limit_price=limit_price,
        )

        # Check for exact hash match first
        existing = self._fingerprints_by_hash.get(new_fp.fingerprint_hash)
        if existing and self._is_within_window(existing):
            time_since = (datetime.utcnow() - existing.created_at).total_seconds()
            return DeduplicationResult(
                is_duplicate=True,
                existing_proposal_id=existing.proposal_id,
                existing_fingerprint=existing,
                time_since_original=time_since,
                reason=f"Exact duplicate found (created {time_since:.0f}s ago)",
            )

        # Check for similar proposals on the same symbol
        symbol_fps = self._fingerprints_by_symbol.get(symbol.upper(), [])
        for fp in symbol_fps:
            if not self._is_within_window(fp):
                continue

            # Check for similar proposal (same symbol, side, similar quantity)
            if self._is_similar(new_fp, fp):
                time_since = (datetime.utcnow() - fp.created_at).total_seconds()
                return DeduplicationResult(
                    is_duplicate=True,
                    existing_proposal_id=fp.proposal_id,
                    existing_fingerprint=fp,
                    time_since_original=time_since,
                    reason=f"Similar proposal found for {symbol} (created {time_since:.0f}s ago)",
                )

        return DeduplicationResult(is_duplicate=False)

    def register(
        self,
        proposal_id: str,
        symbol: str,
        side: str,
        order_type: str,
        quantity: int,
        limit_price: Optional[float] = None,
    ) -> ProposalFingerprint:
        """
        Register a new proposal fingerprint.

        Args:
            proposal_id: Unique proposal ID
            symbol: Trading symbol
            side: "buy" or "sell"
            order_type: Order type
            quantity: Number of shares
            limit_price: Limit price (optional)

        Returns:
            Created ProposalFingerprint
        """
        fp = ProposalFingerprint(
            symbol=symbol.upper(),
            side=side.lower(),
            order_type=order_type.lower(),
            quantity=quantity,
            limit_price=limit_price,
            proposal_id=proposal_id,
        )

        # Store by hash
        self._fingerprints_by_hash[fp.fingerprint_hash] = fp

        # Store by symbol
        symbol_upper = symbol.upper()
        if symbol_upper not in self._fingerprints_by_symbol:
            self._fingerprints_by_symbol[symbol_upper] = []
        self._fingerprints_by_symbol[symbol_upper].append(fp)

        logger.debug(f"Registered proposal {proposal_id}: {symbol} {side} {quantity}")

        return fp

    def check_and_register(
        self,
        proposal_id: str,
        symbol: str,
        side: str,
        order_type: str,
        quantity: int,
        limit_price: Optional[float] = None,
    ) -> DeduplicationResult:
        """
        Check for duplicates and register if not a duplicate.

        Args:
            proposal_id: Unique proposal ID
            symbol: Trading symbol
            side: "buy" or "sell"
            order_type: Order type
            quantity: Number of shares
            limit_price: Limit price (optional)

        Returns:
            DeduplicationResult (with is_duplicate=False if registered)
        """
        result = self.check(symbol, side, order_type, quantity, limit_price)

        if not result.is_duplicate:
            self.register(proposal_id, symbol, side, order_type, quantity, limit_price)

        return result

    def remove(self, proposal_id: str) -> bool:
        """
        Remove a proposal fingerprint.

        Args:
            proposal_id: The proposal ID to remove

        Returns:
            True if found and removed
        """
        # Find and remove from hash index
        to_remove_hash = None
        for hash_key, fp in self._fingerprints_by_hash.items():
            if fp.proposal_id == proposal_id:
                to_remove_hash = hash_key
                break

        if to_remove_hash:
            del self._fingerprints_by_hash[to_remove_hash]

        # Remove from symbol index
        removed = False
        for symbol, fps in self._fingerprints_by_symbol.items():
            for i, fp in enumerate(fps):
                if fp.proposal_id == proposal_id:
                    fps.pop(i)
                    removed = True
                    break
            if removed:
                break

        return removed or to_remove_hash is not None

    def clear(self) -> int:
        """
        Clear all fingerprints.

        Returns:
            Number of fingerprints cleared
        """
        count = len(self._fingerprints_by_hash)
        self._fingerprints_by_hash.clear()
        self._fingerprints_by_symbol.clear()
        return count

    def cleanup_expired(self) -> int:
        """
        Remove expired fingerprints.

        Returns:
            Number of fingerprints removed
        """
        now = datetime.utcnow()
        cutoff = now - self._window
        removed = 0

        # Clean up hash index
        expired_hashes = [
            h for h, fp in self._fingerprints_by_hash.items()
            if fp.created_at < cutoff
        ]
        for h in expired_hashes:
            del self._fingerprints_by_hash[h]
            removed += 1

        # Clean up symbol index
        for symbol in list(self._fingerprints_by_symbol.keys()):
            original = self._fingerprints_by_symbol[symbol]
            filtered = [fp for fp in original if fp.created_at >= cutoff]
            if len(filtered) < len(original):
                self._fingerprints_by_symbol[symbol] = filtered
            if not filtered:
                del self._fingerprints_by_symbol[symbol]

        if removed > 0:
            logger.debug(f"Cleaned up {removed} expired fingerprints")

        self._last_cleanup = now
        return removed

    def get_recent_for_symbol(self, symbol: str) -> list[ProposalFingerprint]:
        """
        Get recent fingerprints for a symbol.

        Args:
            symbol: Trading symbol

        Returns:
            List of recent fingerprints within the window
        """
        fps = self._fingerprints_by_symbol.get(symbol.upper(), [])
        return [fp for fp in fps if self._is_within_window(fp)]

    def _is_within_window(self, fp: ProposalFingerprint) -> bool:
        """Check if a fingerprint is within the dedup window."""
        age = datetime.utcnow() - fp.created_at
        return age < self._window

    def _is_similar(self, new_fp: ProposalFingerprint, existing_fp: ProposalFingerprint) -> bool:
        """
        Check if two fingerprints are similar enough to be considered duplicates.

        Similar means: same symbol, same side, quantity within 20%.
        """
        if new_fp.symbol != existing_fp.symbol:
            return False
        if new_fp.side != existing_fp.side:
            return False

        # Check quantity similarity (within 20%)
        qty_ratio = new_fp.quantity / existing_fp.quantity if existing_fp.quantity else 0
        if not (0.8 <= qty_ratio <= 1.2):
            return False

        return True

    def _maybe_cleanup(self) -> None:
        """Run cleanup if enough time has passed."""
        if datetime.utcnow() - self._last_cleanup > self._cleanup_interval:
            self.cleanup_expired()


# Global deduplicator instance
_default_deduplicator: Optional[ProposalDeduplicator] = None


def get_deduplicator(window_minutes: int = 60) -> ProposalDeduplicator:
    """Get or create the global deduplicator instance."""
    global _default_deduplicator
    if _default_deduplicator is None:
        _default_deduplicator = ProposalDeduplicator(window_minutes=window_minutes)
    return _default_deduplicator


def is_duplicate(
    symbol: str,
    side: str,
    order_type: str,
    quantity: int,
    limit_price: Optional[float] = None,
) -> bool:
    """
    Quick check if a proposal would be a duplicate.

    Uses the global deduplicator.
    """
    dedup = get_deduplicator()
    result = dedup.check(symbol, side, order_type, quantity, limit_price)
    return result.is_duplicate
