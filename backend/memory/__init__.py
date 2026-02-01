"""
Woden Trading Assistant - Memory System

Trade journal, pattern recognition, and mistake tracking.
"""

from backend.memory.manager import (
    MemoryManager,
    get_memory_manager,
    create_memory_manager,
    reset_memory_manager,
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
    "get_memory_manager",
    "create_memory_manager",
    "reset_memory_manager",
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
