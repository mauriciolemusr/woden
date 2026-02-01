"""
Woden Trading Assistant - Persona Module

Self-evolving trading persona with traits, rules, and versioning.
"""

from backend.persona.traits import (
    Persona,
    PersonaTraits,
    TradingStyle,
    TradingRule,
    VoiceSettings,
    LearningSettings,
    TraitChange,
    RuleChange,
    PersonaEvolutionEvent,
    RuleType,
    TradingTimeframe,
    MarketCap,
    CommunicationStyle,
    DetailLevel,
)
from backend.persona.manager import PersonaManager
from backend.persona.snapshot import PersonaSnapshotManager, create_snapshot_callback

__all__ = [
    # Traits
    "Persona",
    "PersonaTraits",
    "TradingStyle",
    "TradingRule",
    "VoiceSettings",
    "LearningSettings",
    "TraitChange",
    "RuleChange",
    "PersonaEvolutionEvent",
    "RuleType",
    "TradingTimeframe",
    "MarketCap",
    "CommunicationStyle",
    "DetailLevel",
    # Manager
    "PersonaManager",
    # Snapshot
    "PersonaSnapshotManager",
    "create_snapshot_callback",
]
