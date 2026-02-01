"""
Woden Trading Assistant - Memory System

Trade journal, pattern recognition, and mistake tracking.
Includes both file-based and database-backed memory storage.
"""

from backend.memory.manager import (
    MemoryManager,
    SessionMemoryContext,
    flush_daily_log_on_session_end,
    get_memory_manager,
    create_memory_manager,
    reset_memory_manager,
    session_memory_context,
)
from backend.memory.journal import (
    TradeJournal,
    TradeEntry,
    TradeOutcome,
)
from backend.memory.patterns import (
    PatternRecognizer,
    Pattern,
    PatternType,
    PatternSignificance,
)
from backend.memory.mistakes import (
    MistakeTracker,
    Mistake,
    MistakeCategory,
    MistakeSeverity,
)

__all__ = [
    # Manager
    "MemoryManager",
    "SessionMemoryContext",
    "flush_daily_log_on_session_end",
    "get_memory_manager",
    "create_memory_manager",
    "reset_memory_manager",
    "session_memory_context",
    # Journal
    "TradeJournal",
    "TradeEntry",
    "TradeOutcome",
    # Patterns
    "PatternRecognizer",
    "Pattern",
    "PatternType",
    "PatternSignificance",
    # Mistakes
    "MistakeTracker",
    "Mistake",
    "MistakeCategory",
    "MistakeSeverity",
]
