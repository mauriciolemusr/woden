"""
Woden Trading Assistant - Memory Manager

Central manager for all memory operations including trade journal,
patterns, mistakes, and decisions. Handles persistence to .woden-memory/
and coordinates with database-backed memory for long-term storage.

The manager supports two storage layers:
1. File-based (fast, append-only JSONL for immediate writes)
2. Database-backed (PostgreSQL with optional pgvector for semantic search)
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, AsyncGenerator

if TYPE_CHECKING:
    from backend.db.repositories.memory_repo import DailyLogRepository, MemoryRepository
    from backend.memory.journal import TradeJournal
    from backend.memory.patterns import PatternRecognizer
    from backend.memory.mistakes import MistakeTracker

logger = logging.getLogger(__name__)


@dataclass
class SessionMemoryContext:
    """
    Session-scoped memory context for accumulating entries.

    Use this as a context manager to accumulate memory entries
    during a trading session. On exit, entries are flushed to
    the daily log and important items promoted to long-term memory.

    Usage:
        async with SessionMemoryContext(daily_repo, memory_repo) as session:
            session.add_note("Started trading session")
            session.add_trade_event("Proposed BUY AAPL", {"symbol": "AAPL"})
            # ... trading activity ...
        # On exit: entries flushed to daily log
    """

    daily_log_repo: "DailyLogRepository"
    memory_repo: "MemoryRepository"
    trading_mode: str = "supervised"
    session_date: date = field(default_factory=date.today)

    # Accumulated entries for the session
    _entries: list[dict] = field(default_factory=list)
    _important_memories: list[dict] = field(default_factory=list)

    def add_note(self, content: str, metadata: dict | None = None) -> None:
        """Add a general note to the session."""
        self._entries.append({
            "timestamp": datetime.utcnow().isoformat(),
            "type": "note",
            "content": content,
            "metadata": metadata or {},
        })

    def add_trade_event(self, content: str, metadata: dict | None = None) -> None:
        """Add a trade-related event to the session."""
        self._entries.append({
            "timestamp": datetime.utcnow().isoformat(),
            "type": "trade",
            "content": content,
            "metadata": metadata or {},
        })

    def add_alert(self, content: str, metadata: dict | None = None) -> None:
        """Add an alert to the session."""
        self._entries.append({
            "timestamp": datetime.utcnow().isoformat(),
            "type": "alert",
            "content": content,
            "metadata": metadata or {},
        })

    def add_observation(self, content: str, metadata: dict | None = None) -> None:
        """Add a market observation to the session."""
        self._entries.append({
            "timestamp": datetime.utcnow().isoformat(),
            "type": "observation",
            "content": content,
            "metadata": metadata or {},
        })

    def mark_for_long_term(
        self,
        category: str,
        content: str,
        summary: str | None = None,
        symbol: str | None = None,
        importance: float = 0.6,
    ) -> None:
        """
        Mark an insight for promotion to long-term memory.

        These will be written to the TradingMemory table on flush.
        """
        self._important_memories.append({
            "category": category,
            "content": content,
            "summary": summary,
            "symbol": symbol,
            "importance": importance,
        })

    async def flush(
        self,
        summary: str | None = None,
        key_insights: list[str] | None = None,
        stats: dict | None = None,
        market_conditions: dict | None = None,
        finalize: bool = False,
    ) -> None:
        """
        Flush accumulated entries to the daily log.

        Args:
            summary: AI-generated summary of the session.
            key_insights: Key insights from the session.
            stats: Trading statistics for the session.
            market_conditions: Market conditions observed.
            finalize: If True, mark the daily log as finalized.
        """
        # Write all accumulated entries to daily log
        for entry in self._entries:
            await self.daily_log_repo.add_entry(
                entry_type=entry["type"],
                content=entry["content"],
                metadata=entry["metadata"],
                log_date=self.session_date,
            )

        # Write important memories to long-term storage
        for memory in self._important_memories:
            await self.memory_repo.write(
                category=memory["category"],
                content=memory["content"],
                summary=memory["summary"],
                symbol=memory["symbol"],
                importance=memory["importance"],
            )

        # Clear accumulated data
        self._entries.clear()
        self._important_memories.clear()

        # Finalize if requested
        if finalize:
            await self.daily_log_repo.finalize(
                log_date=self.session_date,
                summary=summary,
                key_insights=key_insights,
                stats=stats,
                market_conditions=market_conditions,
            )
            logger.info(f"Finalized daily log for {self.session_date}")

    async def __aenter__(self) -> "SessionMemoryContext":
        """Enter the session context."""
        self.add_note(f"Session started in {self.trading_mode} mode")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Exit the session context, flushing entries."""
        if exc_type is not None:
            self.add_alert(f"Session ended with error: {exc_type.__name__}")
        else:
            self.add_note("Session ended normally")

        # Flush entries but don't finalize (allow explicit finalization)
        await self.flush(finalize=False)
        logger.debug(f"Flushed session entries for {self.session_date}")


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


async def flush_daily_log_on_session_end(
    daily_log_repo: "DailyLogRepository",
    memory_repo: "MemoryRepository",
    log_date: date | None = None,
    summary: str | None = None,
    key_insights: list[str] | None = None,
    stats: dict | None = None,
    market_conditions: dict | None = None,
    promote_to_long_term: bool = True,
) -> None:
    """
    Flush and finalize the daily log at session end.

    This implements the pre-compaction pattern where daily entries
    accumulate during the session and are summarized + finalized
    when the session ends.

    Args:
        daily_log_repo: Repository for daily log operations.
        memory_repo: Repository for long-term memory writes.
        log_date: Date of the log to finalize (defaults to today).
        summary: AI-generated summary of the day.
        key_insights: Key insights to extract.
        stats: Trading statistics for the day.
        market_conditions: Market conditions observed.
        promote_to_long_term: If True, promote important entries to memory.
    """
    target_date = log_date or date.today()

    # Get the daily log
    daily_log = await daily_log_repo.get_daily(target_date)
    if not daily_log:
        logger.info(f"No daily log found for {target_date}, nothing to flush")
        return

    if daily_log.is_finalized:
        logger.info(f"Daily log for {target_date} already finalized")
        return

    # Promote important entries to long-term memory
    if promote_to_long_term and daily_log.entries:
        await _promote_entries_to_memory(
            daily_log.entries,
            memory_repo,
            target_date,
        )

    # Finalize the daily log
    await daily_log_repo.finalize(
        log_date=target_date,
        summary=summary,
        key_insights=key_insights,
        stats=stats,
        market_conditions=market_conditions,
    )

    logger.info(f"Flushed and finalized daily log for {target_date}")


async def _promote_entries_to_memory(
    entries: list[dict],
    memory_repo: "MemoryRepository",
    log_date: date,
) -> None:
    """
    Promote important daily log entries to long-term memory.

    Analyzes entries and promotes:
    - Trade decisions (category: decision)
    - Market observations (category: insight)
    - Lessons from the day (category: lesson)
    """
    for entry in entries:
        entry_type = entry.get("type", "note")
        content = entry.get("content", "")
        metadata = entry.get("metadata", {})

        # Determine if entry should be promoted
        should_promote = False
        category = "insight"
        importance = 0.5

        if entry_type == "trade":
            # Trade events are important decisions
            should_promote = True
            category = "decision"
            importance = 0.7
        elif entry_type == "alert":
            # Alerts may be important observations
            should_promote = True
            category = "insight"
            importance = 0.6
        elif entry_type == "observation" and len(content) > 50:
            # Substantial observations worth remembering
            should_promote = True
            category = "insight"
            importance = 0.5

        if should_promote:
            try:
                symbol = metadata.get("symbol")
                await memory_repo.write(
                    category=category,
                    content=content,
                    summary=f"{entry_type.title()} from {log_date}",
                    symbol=symbol,
                    metadata={
                        "source": "daily_log",
                        "log_date": str(log_date),
                        "entry_type": entry_type,
                        **metadata,
                    },
                    importance=importance,
                )
            except Exception as e:
                logger.warning(f"Failed to promote entry to memory: {e}")


@asynccontextmanager
async def session_memory_context(
    daily_log_repo: "DailyLogRepository",
    memory_repo: "MemoryRepository",
    trading_mode: str = "supervised",
) -> AsyncGenerator[SessionMemoryContext, None]:
    """
    Context manager for session-scoped memory accumulation.

    Usage:
        async with session_memory_context(daily_repo, memory_repo) as session:
            session.add_trade_event("Proposed BUY AAPL", {"symbol": "AAPL"})
            # ... more trading activity ...
        # Entries automatically flushed on exit
    """
    context = SessionMemoryContext(
        daily_log_repo=daily_log_repo,
        memory_repo=memory_repo,
        trading_mode=trading_mode,
    )

    async with context:
        yield context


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
