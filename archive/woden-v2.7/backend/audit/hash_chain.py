"""
Woden Trading Assistant - Audit Hash Chain

Implements a hash chain for audit integrity.
Each entry includes SHA-256 hash of the previous entry,
creating a tamper-evident chain of records.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class AuditEventType(str, Enum):
    """Types of auditable events."""
    # Trade lifecycle
    PROPOSAL_CREATED = "proposal_created"
    PROPOSAL_CONFIRMED = "proposal_confirmed"
    PROPOSAL_REJECTED = "proposal_rejected"
    PROPOSAL_EXPIRED = "proposal_expired"
    PROPOSAL_MODIFIED = "proposal_modified"

    ORDER_SUBMITTED = "order_submitted"
    ORDER_FILLED = "order_filled"
    ORDER_CANCELLED = "order_cancelled"
    ORDER_FAILED = "order_failed"

    POSITION_OPENED = "position_opened"
    POSITION_CLOSED = "position_closed"
    STOP_MODIFIED = "stop_modified"
    STOP_TRIGGERED = "stop_triggered"

    # System events
    SYSTEM_START = "system_start"
    SYSTEM_STOP = "system_stop"
    CONFIG_CHANGED = "config_changed"
    MODE_CHANGED = "mode_changed"

    # Persona evolution
    PERSONA_SNAPSHOT = "persona_snapshot"
    RULE_ADDED = "rule_added"
    RULE_MODIFIED = "rule_modified"
    RULE_REMOVED = "rule_removed"
    REFLECTION_COMPLETED = "reflection_completed"

    # Authentication
    BROKER_CONNECTED = "broker_connected"
    BROKER_DISCONNECTED = "broker_disconnected"
    AUTH_TOKEN_REFRESHED = "auth_token_refreshed"

    # Errors
    ERROR_OCCURRED = "error_occurred"
    GUARDRAIL_TRIGGERED = "guardrail_triggered"


@dataclass
class AuditEntry:
    """
    A single entry in the audit hash chain.

    Each entry is immutable and includes the hash of the previous entry.
    """
    # Entry ID (sequential)
    sequence: int

    # Event details
    event_type: AuditEventType
    timestamp: datetime

    # Event data
    data: dict[str, Any] = field(default_factory=dict)

    # Actor (who/what initiated the event)
    actor: str = "system"  # "system", "user", "scheduler", etc.

    # Hash chain
    previous_hash: str | None = None
    entry_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "sequence": self.sequence,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "data": self.data,
            "actor": self.actor,
            "previous_hash": self.previous_hash,
            "entry_hash": self.entry_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditEntry:
        """Create AuditEntry from dictionary."""
        return cls(
            sequence=data["sequence"],
            event_type=AuditEventType(data["event_type"]),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            data=data.get("data", {}),
            actor=data.get("actor", "system"),
            previous_hash=data.get("previous_hash"),
            entry_hash=data.get("entry_hash"),
        )

    def compute_hash(self, previous_hash: str | None = None) -> str:
        """
        Compute SHA-256 hash for this entry.

        The hash includes:
        - sequence number
        - event type
        - timestamp
        - data (JSON serialized)
        - actor
        - previous hash

        This creates a chain where modifying any entry
        would invalidate all subsequent hashes.
        """
        # Create a deterministic representation
        hash_input = {
            "sequence": self.sequence,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "data": self.data,
            "actor": self.actor,
            "previous_hash": previous_hash,
        }

        # Serialize deterministically (sorted keys, no spaces)
        json_str = json.dumps(hash_input, sort_keys=True, separators=(",", ":"), default=str)

        return hashlib.sha256(json_str.encode()).hexdigest()


class AuditHashChain:
    """
    Hash chain for audit integrity.

    Key properties:
    1. Each entry includes SHA-256 of previous entry
    2. Entries are append-only (never modified)
    3. Chain can be verified for tampering
    4. Stored in monthly JSONL files
    """

    # Genesis hash (used for first entry)
    GENESIS_HASH = "0" * 64  # 64 zeros

    def __init__(self, audit_dir: Path):
        """
        Initialize the audit hash chain.

        Args:
            audit_dir: Directory to store audit files
        """
        self._audit_dir = audit_dir
        self._lock = asyncio.Lock()
        self._initialized = False

        # Chain state
        self._sequence: int = 0
        self._last_hash: str = self.GENESIS_HASH

        # Buffer for batched writes
        self._write_buffer: list[AuditEntry] = []
        self._buffer_size = 5  # Flush after this many entries

    async def initialize(self) -> None:
        """
        Initialize the hash chain.

        Reads existing entries to restore chain state.
        """
        self._audit_dir.mkdir(parents=True, exist_ok=True)

        # Restore state from existing entries
        await self._restore_chain_state()
        self._initialized = True

        logger.info(
            f"Audit hash chain initialized. Sequence: {self._sequence}, "
            f"Last hash: {self._last_hash[:16]}..."
        )

    async def _restore_chain_state(self) -> None:
        """Restore chain state from existing audit files."""
        # Find all audit files
        files = sorted(self._audit_dir.glob("audit_*.jsonl"))

        if not files:
            self._sequence = 0
            self._last_hash = self.GENESIS_HASH
            return

        # Read the last file to find last entry
        last_file = files[-1]

        with open(last_file, "rb") as f:
            # Read the last line
            f.seek(0, 2)  # End of file
            size = f.tell()
            if size == 0:
                return

            # Find last line
            buffer = b""
            pos = size - 1
            while pos >= 0:
                f.seek(pos)
                char = f.read(1)
                if char == b"\n" and buffer:
                    break
                buffer = char + buffer
                pos -= 1

            if buffer:
                try:
                    data = json.loads(buffer.decode())
                    self._sequence = data.get("sequence", 0)
                    self._last_hash = data.get("entry_hash", self.GENESIS_HASH)
                except json.JSONDecodeError:
                    logger.error("Failed to parse last audit entry")

    def _get_audit_file(self, dt: datetime | None = None) -> Path:
        """Get the audit file path for a given date."""
        if dt is None:
            dt = datetime.utcnow()
        return self._audit_dir / f"audit_{dt.strftime('%Y-%m')}.jsonl"

    async def append(
        self,
        event_type: AuditEventType,
        data: dict[str, Any] | None = None,
        actor: str = "system",
    ) -> AuditEntry:
        """
        Append a new entry to the hash chain.

        Args:
            event_type: Type of audit event
            data: Event data
            actor: Who/what initiated the event

        Returns:
            The created audit entry
        """
        if not self._initialized:
            raise RuntimeError("Audit hash chain not initialized")

        async with self._lock:
            # Create new entry
            self._sequence += 1
            entry = AuditEntry(
                sequence=self._sequence,
                event_type=event_type,
                timestamp=datetime.utcnow(),
                data=data or {},
                actor=actor,
                previous_hash=self._last_hash,
            )

            # Compute hash
            entry.entry_hash = entry.compute_hash(self._last_hash)

            # Update state
            self._last_hash = entry.entry_hash

            # Add to buffer
            self._write_buffer.append(entry)

            # Flush if buffer is full
            if len(self._write_buffer) >= self._buffer_size:
                await self._flush_buffer()

        logger.debug(
            f"Audit entry {entry.sequence}: {event_type.value} "
            f"(hash: {entry.entry_hash[:16]}...)"
        )
        return entry

    async def _flush_buffer(self) -> None:
        """Flush the write buffer to disk."""
        if not self._write_buffer:
            return

        # Group entries by file (month)
        entries_by_file: dict[Path, list[AuditEntry]] = {}
        for entry in self._write_buffer:
            file_path = self._get_audit_file(entry.timestamp)
            if file_path not in entries_by_file:
                entries_by_file[file_path] = []
            entries_by_file[file_path].append(entry)

        # Write each file
        for file_path, entries in entries_by_file.items():
            with open(file_path, "a") as f:
                for entry in entries:
                    f.write(json.dumps(entry.to_dict(), default=str) + "\n")

        count = len(self._write_buffer)
        self._write_buffer.clear()
        logger.debug(f"Flushed {count} audit entries to disk")

    async def flush(self) -> None:
        """Explicitly flush the write buffer."""
        async with self._lock:
            await self._flush_buffer()

    async def verify_chain(self) -> tuple[bool, list[str]]:
        """
        Verify the integrity of the entire hash chain.

        Returns:
            Tuple of (is_valid, list of error messages)
        """
        errors: list[str] = []
        expected_hash: str | None = None
        expected_sequence = 0

        # Read all files in order
        files = sorted(self._audit_dir.glob("audit_*.jsonl"))

        for file_path in files:
            with open(file_path) as f:
                line_num = 0
                for line in f:
                    line_num += 1
                    if not line.strip():
                        continue

                    try:
                        data = json.loads(line)
                        entry = AuditEntry.from_dict(data)

                        # Check sequence
                        expected_sequence += 1
                        if entry.sequence != expected_sequence:
                            errors.append(
                                f"{file_path.name}:{line_num} - Sequence gap. "
                                f"Expected {expected_sequence}, got {entry.sequence}"
                            )
                            expected_sequence = entry.sequence

                        # Check previous hash
                        if expected_hash is not None:
                            if entry.previous_hash != expected_hash:
                                errors.append(
                                    f"{file_path.name}:{line_num} - Previous hash mismatch. "
                                    f"Chain may be broken at sequence {entry.sequence}"
                                )
                        else:
                            # First entry should have genesis hash
                            if entry.previous_hash != self.GENESIS_HASH:
                                errors.append(
                                    f"{file_path.name}:{line_num} - First entry should have genesis hash"
                                )

                        # Verify entry hash
                        computed_hash = entry.compute_hash(entry.previous_hash)
                        if entry.entry_hash != computed_hash:
                            errors.append(
                                f"{file_path.name}:{line_num} - Entry hash mismatch. "
                                f"Entry {entry.sequence} may have been tampered with"
                            )

                        expected_hash = entry.entry_hash

                    except json.JSONDecodeError as e:
                        errors.append(f"{file_path.name}:{line_num} - Invalid JSON: {e}")
                    except Exception as e:
                        errors.append(f"{file_path.name}:{line_num} - Error: {e}")

        is_valid = len(errors) == 0
        if is_valid:
            logger.info(f"Hash chain verified. {expected_sequence} entries valid.")
        else:
            logger.error(f"Hash chain verification failed. {len(errors)} errors found.")

        return is_valid, errors

    async def get_entries(
        self,
        start_sequence: int | None = None,
        end_sequence: int | None = None,
        event_type: AuditEventType | None = None,
        actor: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int | None = None,
    ) -> list[AuditEntry]:
        """
        Query audit entries.

        Args:
            start_sequence: Start from this sequence (inclusive)
            end_sequence: End at this sequence (inclusive)
            event_type: Filter by event type
            actor: Filter by actor
            start_time: Filter by start time
            end_time: Filter by end time
            limit: Maximum entries to return

        Returns:
            List of matching entries
        """
        entries: list[AuditEntry] = []

        # Include buffered entries
        for entry in self._write_buffer:
            if self._matches_filters(entry, start_sequence, end_sequence, event_type, actor, start_time, end_time):
                entries.append(entry)

        # Read from files
        files = sorted(self._audit_dir.glob("audit_*.jsonl"))

        for file_path in files:
            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue

                    data = json.loads(line)
                    entry = AuditEntry.from_dict(data)

                    if self._matches_filters(entry, start_sequence, end_sequence, event_type, actor, start_time, end_time):
                        entries.append(entry)

                    if limit and len(entries) >= limit:
                        break

            if limit and len(entries) >= limit:
                break

        # Sort by sequence
        entries.sort(key=lambda e: e.sequence)

        if limit:
            entries = entries[:limit]

        return entries

    def _matches_filters(
        self,
        entry: AuditEntry,
        start_sequence: int | None,
        end_sequence: int | None,
        event_type: AuditEventType | None,
        actor: str | None,
        start_time: datetime | None,
        end_time: datetime | None,
    ) -> bool:
        """Check if an entry matches the given filters."""
        if start_sequence and entry.sequence < start_sequence:
            return False
        if end_sequence and entry.sequence > end_sequence:
            return False
        if event_type and entry.event_type != event_type:
            return False
        if actor and entry.actor != actor:
            return False
        if start_time and entry.timestamp < start_time:
            return False
        if end_time and entry.timestamp > end_time:
            return False
        return True

    async def get_entry_by_sequence(self, sequence: int) -> AuditEntry | None:
        """Get a specific entry by sequence number."""
        entries = await self.get_entries(start_sequence=sequence, end_sequence=sequence, limit=1)
        return entries[0] if entries else None

    async def get_latest_entries(self, count: int = 50) -> list[AuditEntry]:
        """Get the most recent entries."""
        # Read from end of files
        entries: list[AuditEntry] = []

        # Include buffer
        entries.extend(self._write_buffer)

        # Read files in reverse
        files = sorted(self._audit_dir.glob("audit_*.jsonl"), reverse=True)

        for file_path in files:
            with open(file_path) as f:
                file_entries = []
                for line in f:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    file_entries.append(AuditEntry.from_dict(data))

                # Add in reverse order
                entries.extend(reversed(file_entries))

                if len(entries) >= count:
                    break

        # Sort by sequence descending and take first `count`
        entries.sort(key=lambda e: e.sequence, reverse=True)
        return entries[:count]

    async def get_entries_for_trade(self, trade_id: str) -> list[AuditEntry]:
        """Get all audit entries related to a specific trade."""
        entries = await self.get_entries()
        return [
            e for e in entries
            if e.data.get("trade_id") == trade_id or
            e.data.get("proposal_id") == trade_id or
            e.data.get("order_id") == trade_id
        ]

    @property
    def current_sequence(self) -> int:
        """Get the current sequence number."""
        return self._sequence

    @property
    def last_hash(self) -> str:
        """Get the hash of the last entry."""
        return self._last_hash

    async def get_chain_summary(self) -> dict:
        """
        Get a summary of the hash chain.

        Returns:
            Dictionary with chain statistics
        """
        entries_by_type: dict[str, int] = {}
        entries_by_actor: dict[str, int] = {}
        first_timestamp: datetime | None = None
        last_timestamp: datetime | None = None

        files = sorted(self._audit_dir.glob("audit_*.jsonl"))

        total_entries = 0
        for file_path in files:
            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue

                    data = json.loads(line)
                    total_entries += 1

                    event_type = data.get("event_type", "unknown")
                    actor = data.get("actor", "unknown")

                    entries_by_type[event_type] = entries_by_type.get(event_type, 0) + 1
                    entries_by_actor[actor] = entries_by_actor.get(actor, 0) + 1

                    timestamp = datetime.fromisoformat(data["timestamp"])
                    if first_timestamp is None or timestamp < first_timestamp:
                        first_timestamp = timestamp
                    if last_timestamp is None or timestamp > last_timestamp:
                        last_timestamp = timestamp

        return {
            "total_entries": total_entries + len(self._write_buffer),
            "current_sequence": self._sequence,
            "last_hash": self._last_hash,
            "first_entry": first_timestamp.isoformat() if first_timestamp else None,
            "last_entry": last_timestamp.isoformat() if last_timestamp else None,
            "entries_by_type": entries_by_type,
            "entries_by_actor": entries_by_actor,
            "pending_writes": len(self._write_buffer),
        }
