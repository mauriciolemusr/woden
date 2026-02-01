"""
Woden Trading Assistant - Memory Manager

Central manager for all memory operations including trade journal,
patterns, mistakes, and decisions. Handles persistence to .woden-memory/
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.memory.journal import TradeJournal
    from backend.memory.patterns import PatternRecognizer
    from backend.memory.mistakes import MistakeTracker

logger = logging.getLogger(__name__)


class MemoryManager:
    """
    Central manager for Woden's trading memory system.

    Coordinates:
    - Trade journal (append-only JSONL)
    - Pattern recognition (async analysis)
    - Mistake tracking
    - Decision logging

    All data persisted to .woden-memory/ directory.
    """

    # Base memory directory
    DEFAULT_MEMORY_DIR = ".woden-memory"

    # Subdirectories
    TRADES_DIR = "trades"
    PATTERNS_DIR = "patterns"
    DECISIONS_DIR = "decisions"
    REFLECTIONS_DIR = "reflections"
    MISTAKES_DIR = "mistakes"
    PERSONA_DIR = "persona"

    def __init__(
        self,
        memory_dir: str | Path | None = None,
        project_root: Path | None = None
    ):
        """
        Initialize the memory manager.

        Args:
            memory_dir: Custom memory directory path. If None, uses DEFAULT_MEMORY_DIR
            project_root: Project root directory. If None, uses current working directory
        """
        self._project_root = project_root or Path.cwd()

        if memory_dir:
            self._memory_dir = Path(memory_dir)
        else:
            self._memory_dir = self._project_root / self.DEFAULT_MEMORY_DIR

        self._initialized = False

        # Lazy-loaded components
        self._journal: TradeJournal | None = None
        self._pattern_recognizer: PatternRecognizer | None = None
        self._mistake_tracker: MistakeTracker | None = None

        # Background task for pattern recognition
        self._pattern_task: asyncio.Task | None = None
        self._shutdown_event = asyncio.Event()

    @property
    def memory_dir(self) -> Path:
        """Get the memory directory path."""
        return self._memory_dir

    @property
    def trades_dir(self) -> Path:
        """Get the trades directory path."""
        return self._memory_dir / self.TRADES_DIR

    @property
    def patterns_dir(self) -> Path:
        """Get the patterns directory path."""
        return self._memory_dir / self.PATTERNS_DIR

    @property
    def decisions_dir(self) -> Path:
        """Get the decisions directory path."""
        return self._memory_dir / self.DECISIONS_DIR

    @property
    def reflections_dir(self) -> Path:
        """Get the reflections directory path."""
        return self._memory_dir / self.REFLECTIONS_DIR

    @property
    def mistakes_dir(self) -> Path:
        """Get the mistakes directory path."""
        return self._memory_dir / self.MISTAKES_DIR

    @property
    def persona_dir(self) -> Path:
        """Get the persona directory path."""
        return self._memory_dir / self.PERSONA_DIR

    async def initialize(self) -> None:
        """
        Initialize the memory system.

        Creates all required directories and initializes components.
        """
        if self._initialized:
            logger.warning("Memory manager already initialized")
            return

        logger.info(f"Initializing memory system at {self._memory_dir}")

        # Create all directories
        dirs = [
            self._memory_dir,
            self.trades_dir,
            self.patterns_dir,
            self.decisions_dir,
            self.reflections_dir,
            self.mistakes_dir,
            self.persona_dir,
        ]

        for dir_path in dirs:
            dir_path.mkdir(parents=True, exist_ok=True)
            logger.debug(f"Ensured directory exists: {dir_path}")

        # Initialize components
        await self._init_components()

        self._initialized = True
        logger.info("Memory system initialized successfully")

    async def _init_components(self) -> None:
        """Initialize memory components (lazy imports to avoid circular deps)."""
        from backend.memory.journal import TradeJournal
        from backend.memory.patterns import PatternRecognizer
        from backend.memory.mistakes import MistakeTracker

        self._journal = TradeJournal(self.trades_dir)
        self._pattern_recognizer = PatternRecognizer(self.patterns_dir)
        self._mistake_tracker = MistakeTracker(self.mistakes_dir)

        await self._journal.initialize()
        await self._pattern_recognizer.initialize()
        await self._mistake_tracker.initialize()

    @property
    def journal(self) -> TradeJournal:
        """Get the trade journal. Raises if not initialized."""
        if not self._journal:
            raise RuntimeError("Memory manager not initialized. Call initialize() first.")
        return self._journal

    @property
    def pattern_recognizer(self) -> PatternRecognizer:
        """Get the pattern recognizer. Raises if not initialized."""
        if not self._pattern_recognizer:
            raise RuntimeError("Memory manager not initialized. Call initialize() first.")
        return self._pattern_recognizer

    @property
    def mistake_tracker(self) -> MistakeTracker:
        """Get the mistake tracker. Raises if not initialized."""
        if not self._mistake_tracker:
            raise RuntimeError("Memory manager not initialized. Call initialize() first.")
        return self._mistake_tracker

    async def shutdown(self) -> None:
        """
        Shutdown the memory system gracefully.

        Cancels background tasks and flushes any pending writes.
        """
        logger.info("Shutting down memory system...")

        self._shutdown_event.set()

        # Cancel pattern recognition task if running
        if self._pattern_task and not self._pattern_task.done():
            self._pattern_task.cancel()
            try:
                await self._pattern_task
            except asyncio.CancelledError:
                pass

        # Flush journal
        if self._journal:
            await self._journal.flush()

        self._initialized = False
        logger.info("Memory system shut down")

    async def log_decision(
        self,
        decision_type: str,
        description: str,
        context: dict | None = None,
        related_trade_id: str | None = None,
    ) -> str:
        """
        Log a decision to the decisions directory.

        Args:
            decision_type: Type of decision (e.g., "entry", "exit", "size", "skip")
            description: Human-readable description of the decision
            context: Additional context data
            related_trade_id: ID of related trade, if any

        Returns:
            Decision ID
        """
        if not self._initialized:
            raise RuntimeError("Memory manager not initialized")

        decision_id = f"dec_{datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')}"

        decision = {
            "id": decision_id,
            "type": decision_type,
            "description": description,
            "context": context or {},
            "related_trade_id": related_trade_id,
            "timestamp": datetime.utcnow().isoformat(),
        }

        # Append to today's decision log
        today = datetime.utcnow().strftime("%Y-%m-%d")
        decision_file = self.decisions_dir / f"decisions_{today}.jsonl"

        with open(decision_file, "a") as f:
            f.write(json.dumps(decision) + "\n")

        logger.debug(f"Logged decision: {decision_id} - {decision_type}")
        return decision_id

    async def log_reflection(
        self,
        reflection_type: str,
        content: str,
        insights: list[str] | None = None,
        proposed_changes: dict | None = None,
    ) -> str:
        """
        Log a reflection from the evolution system.

        Args:
            reflection_type: Type of reflection (e.g., "trade_review", "weekly", "monthly")
            content: Full reflection content
            insights: List of key insights extracted
            proposed_changes: Any proposed persona/rule changes

        Returns:
            Reflection ID
        """
        if not self._initialized:
            raise RuntimeError("Memory manager not initialized")

        reflection_id = f"ref_{datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')}"

        reflection = {
            "id": reflection_id,
            "type": reflection_type,
            "content": content,
            "insights": insights or [],
            "proposed_changes": proposed_changes or {},
            "timestamp": datetime.utcnow().isoformat(),
        }

        # Append to today's reflection log
        today = datetime.utcnow().strftime("%Y-%m-%d")
        reflection_file = self.reflections_dir / f"reflections_{today}.jsonl"

        with open(reflection_file, "a") as f:
            f.write(json.dumps(reflection) + "\n")

        logger.debug(f"Logged reflection: {reflection_id} - {reflection_type}")
        return reflection_id

    async def get_recent_decisions(
        self,
        limit: int = 50,
        decision_type: str | None = None,
    ) -> list[dict]:
        """
        Get recent decisions from the log.

        Args:
            limit: Maximum number of decisions to return
            decision_type: Filter by type, if specified

        Returns:
            List of decision dicts, most recent first
        """
        decisions = []

        # Get all decision files, sorted descending by date
        decision_files = sorted(
            self.decisions_dir.glob("decisions_*.jsonl"),
            reverse=True
        )

        for file_path in decision_files:
            if len(decisions) >= limit:
                break

            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue
                    decision = json.loads(line)
                    if decision_type and decision.get("type") != decision_type:
                        continue
                    decisions.append(decision)
                    if len(decisions) >= limit:
                        break

        # Sort by timestamp descending and limit
        decisions.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return decisions[:limit]

    async def get_recent_reflections(
        self,
        limit: int = 20,
        reflection_type: str | None = None,
    ) -> list[dict]:
        """
        Get recent reflections from the log.

        Args:
            limit: Maximum number of reflections to return
            reflection_type: Filter by type, if specified

        Returns:
            List of reflection dicts, most recent first
        """
        reflections = []

        # Get all reflection files, sorted descending by date
        reflection_files = sorted(
            self.reflections_dir.glob("reflections_*.jsonl"),
            reverse=True
        )

        for file_path in reflection_files:
            if len(reflections) >= limit:
                break

            with open(file_path) as f:
                for line in f:
                    if not line.strip():
                        continue
                    reflection = json.loads(line)
                    if reflection_type and reflection.get("type") != reflection_type:
                        continue
                    reflections.append(reflection)
                    if len(reflections) >= limit:
                        break

        # Sort by timestamp descending and limit
        reflections.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return reflections[:limit]

    async def trigger_pattern_analysis(self, trade_id: str) -> None:
        """
        Trigger async pattern analysis after a trade closes.

        This runs in the background and doesn't block.

        Args:
            trade_id: ID of the closed trade to analyze
        """
        if not self._pattern_recognizer:
            logger.warning("Pattern recognizer not initialized, skipping analysis")
            return

        async def _analyze():
            try:
                await self._pattern_recognizer.analyze_trade(trade_id, self.journal)
            except Exception as e:
                logger.error(f"Pattern analysis failed for trade {trade_id}: {e}")

        # Run in background without awaiting
        self._pattern_task = asyncio.create_task(_analyze())
        logger.debug(f"Triggered pattern analysis for trade {trade_id}")

    def get_memory_stats(self) -> dict:
        """
        Get statistics about the memory system.

        Returns:
            Dictionary with memory stats
        """
        stats = {
            "initialized": self._initialized,
            "memory_dir": str(self._memory_dir),
            "trades_count": 0,
            "patterns_count": 0,
            "decisions_count": 0,
            "reflections_count": 0,
            "mistakes_count": 0,
        }

        if not self._initialized:
            return stats

        # Count entries in each directory
        for file_path in self.trades_dir.glob("*.jsonl"):
            with open(file_path) as f:
                stats["trades_count"] += sum(1 for line in f if line.strip())

        for file_path in self.patterns_dir.glob("*.json"):
            stats["patterns_count"] += 1

        for file_path in self.decisions_dir.glob("*.jsonl"):
            with open(file_path) as f:
                stats["decisions_count"] += sum(1 for line in f if line.strip())

        for file_path in self.reflections_dir.glob("*.jsonl"):
            with open(file_path) as f:
                stats["reflections_count"] += sum(1 for line in f if line.strip())

        for file_path in self.mistakes_dir.glob("*.jsonl"):
            with open(file_path) as f:
                stats["mistakes_count"] += sum(1 for line in f if line.strip())

        return stats


# Singleton instance
_memory_manager: MemoryManager | None = None


def get_memory_manager() -> MemoryManager:
    """
    Get the global memory manager instance.

    Returns:
        The singleton MemoryManager instance

    Raises:
        RuntimeError: If manager hasn't been created with create_memory_manager()
    """
    global _memory_manager
    if _memory_manager is None:
        raise RuntimeError(
            "Memory manager not created. Call create_memory_manager() first."
        )
    return _memory_manager


def create_memory_manager(
    memory_dir: str | Path | None = None,
    project_root: Path | None = None
) -> MemoryManager:
    """
    Create or get the global memory manager instance.

    Args:
        memory_dir: Custom memory directory path
        project_root: Project root directory

    Returns:
        The MemoryManager instance
    """
    global _memory_manager
    if _memory_manager is None:
        _memory_manager = MemoryManager(memory_dir, project_root)
    return _memory_manager


async def reset_memory_manager() -> None:
    """
    Reset the global memory manager (for testing).

    Shuts down the existing manager and clears the singleton.
    """
    global _memory_manager
    if _memory_manager is not None:
        await _memory_manager.shutdown()
        _memory_manager = None
