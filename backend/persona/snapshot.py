"""
Woden Trading Assistant - Persona Snapshotting

Creates and manages snapshots of the persona before every modification.
This enables rollback and audit of persona evolution.
"""

import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

from backend.persona.traits import Persona, PersonaEvolutionEvent

logger = logging.getLogger(__name__)


class SnapshotMetadata:
    """Metadata about a snapshot."""

    def __init__(
        self,
        version: int,
        timestamp: datetime,
        reason: str,
        checksum: str,
        filename: str,
        previous_version: Optional[int] = None,
    ):
        self.version = version
        self.timestamp = timestamp
        self.reason = reason
        self.checksum = checksum
        self.filename = filename
        self.previous_version = previous_version

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "timestamp": self.timestamp.isoformat(),
            "reason": self.reason,
            "checksum": self.checksum,
            "filename": self.filename,
            "previous_version": self.previous_version,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SnapshotMetadata":
        return cls(
            version=data["version"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            reason=data["reason"],
            checksum=data["checksum"],
            filename=data["filename"],
            previous_version=data.get("previous_version"),
        )


class PersonaSnapshotManager:
    """
    Manages persona snapshots for audit and rollback.

    Snapshots are created:
    - Before any trait change
    - Before any rule change
    - Before any persona evolution
    - On explicit request (manual backup)

    Directory structure:
    .woden-memory/persona/
    ├── current.yaml           # Current active persona
    ├── snapshots/
    │   ├── index.yaml         # Snapshot metadata index
    │   ├── snapshot_v1.yaml   # Persona at version 1
    │   ├── snapshot_v2.yaml   # Persona at version 2
    │   └── ...
    └── evolution/
        └── events.jsonl       # Evolution event log (append-only)
    """

    def __init__(self, memory_path: Path, max_snapshots: int = 100):
        """
        Initialize the snapshot manager.

        Args:
            memory_path: Path to .woden-memory/persona/
            max_snapshots: Maximum number of snapshots to retain
        """
        self.memory_path = memory_path
        self.snapshots_path = memory_path / "snapshots"
        self.evolution_path = memory_path / "evolution"
        self.max_snapshots = max_snapshots
        self._index: Optional[dict] = None

    def _ensure_directories(self) -> None:
        """Ensure required directories exist."""
        self.snapshots_path.mkdir(parents=True, exist_ok=True)
        self.evolution_path.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> dict:
        """Load or initialize the snapshot index."""
        if self._index is not None:
            return self._index

        index_path = self.snapshots_path / "index.yaml"
        if index_path.exists():
            with open(index_path, "r") as f:
                self._index = yaml.safe_load(f) or {"snapshots": []}
        else:
            self._index = {"snapshots": []}

        return self._index

    def _save_index(self) -> None:
        """Save the snapshot index."""
        self._ensure_directories()
        index_path = self.snapshots_path / "index.yaml"
        with open(index_path, "w") as f:
            yaml.dump(self._index, f, default_flow_style=False)

    def _compute_checksum(self, persona: Persona) -> str:
        """Compute a checksum for a persona state."""
        # Serialize to JSON for consistent hashing
        data = persona.model_dump_json(exclude={"updated_at"})
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def create_snapshot(self, persona: Persona, reason: str) -> SnapshotMetadata:
        """
        Create a snapshot of the current persona.

        Args:
            persona: The persona to snapshot
            reason: Why this snapshot is being created

        Returns:
            SnapshotMetadata for the created snapshot
        """
        self._ensure_directories()
        index = self._load_index()

        # Determine previous version
        previous_version = None
        if index["snapshots"]:
            previous_version = index["snapshots"][-1]["version"]

        # Create snapshot
        checksum = self._compute_checksum(persona)
        filename = f"snapshot_v{persona.version}.yaml"
        snapshot_path = self.snapshots_path / filename

        # Serialize persona
        with open(snapshot_path, "w") as f:
            yaml.dump(
                {
                    "persona": persona.model_dump(mode="json"),
                    "snapshot_metadata": {
                        "created_at": datetime.utcnow().isoformat(),
                        "reason": reason,
                        "checksum": checksum,
                    },
                },
                f,
                default_flow_style=False,
            )

        # Create metadata
        metadata = SnapshotMetadata(
            version=persona.version,
            timestamp=datetime.utcnow(),
            reason=reason,
            checksum=checksum,
            filename=filename,
            previous_version=previous_version,
        )

        # Update index
        index["snapshots"].append(metadata.to_dict())
        self._index = index
        self._save_index()

        # Cleanup old snapshots if needed
        self._cleanup_old_snapshots()

        logger.info(f"Created snapshot v{persona.version}: {reason}")
        return metadata

    def _cleanup_old_snapshots(self) -> None:
        """Remove old snapshots beyond the retention limit."""
        index = self._load_index()

        while len(index["snapshots"]) > self.max_snapshots:
            oldest = index["snapshots"].pop(0)
            snapshot_path = self.snapshots_path / oldest["filename"]
            if snapshot_path.exists():
                snapshot_path.unlink()
                logger.info(f"Removed old snapshot: {oldest['filename']}")

        self._index = index
        self._save_index()

    def get_snapshot(self, version: int) -> Optional[Persona]:
        """
        Load a specific persona version from snapshots.

        Args:
            version: Version number to load

        Returns:
            Persona if found, None otherwise
        """
        filename = f"snapshot_v{version}.yaml"
        snapshot_path = self.snapshots_path / filename

        if not snapshot_path.exists():
            logger.warning(f"Snapshot v{version} not found")
            return None

        with open(snapshot_path, "r") as f:
            data = yaml.safe_load(f)

        # Parse persona from snapshot
        from backend.persona.manager import PersonaManager

        # Create a temporary manager to use its parsing logic
        temp_manager = PersonaManager(
            config_path=Path("/dev/null"),
            memory_path=self.memory_path,
        )
        return temp_manager._dict_to_persona(data["persona"])

    def list_snapshots(self) -> list[SnapshotMetadata]:
        """List all available snapshots."""
        index = self._load_index()
        return [SnapshotMetadata.from_dict(s) for s in index["snapshots"]]

    def get_latest_snapshot(self) -> Optional[SnapshotMetadata]:
        """Get metadata for the latest snapshot."""
        index = self._load_index()
        if not index["snapshots"]:
            return None
        return SnapshotMetadata.from_dict(index["snapshots"][-1])

    def log_evolution_event(self, event: PersonaEvolutionEvent) -> None:
        """
        Log an evolution event to the append-only event log.

        Args:
            event: The evolution event to log
        """
        self._ensure_directories()
        events_path = self.evolution_path / "events.jsonl"

        with open(events_path, "a") as f:
            f.write(event.model_dump_json() + "\n")

        logger.info(f"Logged evolution event: {event.id}")

    def get_evolution_events(
        self, since: Optional[datetime] = None, limit: int = 100
    ) -> list[PersonaEvolutionEvent]:
        """
        Retrieve evolution events from the log.

        Args:
            since: Only return events after this timestamp
            limit: Maximum number of events to return

        Returns:
            List of evolution events
        """
        events_path = self.evolution_path / "events.jsonl"
        if not events_path.exists():
            return []

        events = []
        with open(events_path, "r") as f:
            for line in f:
                if line.strip():
                    event = PersonaEvolutionEvent.model_validate_json(line)
                    if since is None or event.timestamp > since:
                        events.append(event)

        # Return most recent first, limited
        return sorted(events, key=lambda e: e.timestamp, reverse=True)[:limit]

    def verify_snapshot_integrity(self, version: int) -> bool:
        """
        Verify the integrity of a snapshot.

        Args:
            version: Version to verify

        Returns:
            True if snapshot is valid
        """
        index = self._load_index()

        # Find metadata for this version
        metadata = None
        for s in index["snapshots"]:
            if s["version"] == version:
                metadata = SnapshotMetadata.from_dict(s)
                break

        if metadata is None:
            logger.error(f"No metadata found for version {version}")
            return False

        # Load persona and verify checksum
        persona = self.get_snapshot(version)
        if persona is None:
            return False

        computed_checksum = self._compute_checksum(persona)
        if computed_checksum != metadata.checksum:
            logger.error(
                f"Checksum mismatch for v{version}: "
                f"expected {metadata.checksum}, got {computed_checksum}"
            )
            return False

        return True

    def get_change_history(
        self, from_version: int, to_version: int
    ) -> list[dict]:
        """
        Get the history of changes between two versions.

        Args:
            from_version: Starting version
            to_version: Ending version

        Returns:
            List of change summaries
        """
        changes = []
        events = self.get_evolution_events()

        for event in events:
            if from_version <= event.persona_version_before < to_version:
                changes.append({
                    "version_before": event.persona_version_before,
                    "version_after": event.persona_version_after,
                    "trigger": event.trigger,
                    "summary": event.summary,
                    "trait_changes": len(event.trait_changes),
                    "rule_changes": len(event.rule_changes),
                    "timestamp": event.timestamp,
                })

        return sorted(changes, key=lambda c: c["version_before"])


def create_snapshot_callback(
    snapshot_manager: PersonaSnapshotManager,
) -> callable:
    """
    Create a callback function for use with PersonaManager.

    Args:
        snapshot_manager: The snapshot manager to use

    Returns:
        Callback function (persona, reason) -> None
    """

    def callback(persona: Persona, reason: str) -> None:
        snapshot_manager.create_snapshot(persona, reason)

    return callback
