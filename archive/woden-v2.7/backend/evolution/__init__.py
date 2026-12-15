"""
Woden Trading Assistant - Evolution Module

Self-evolution system for trading persona with guardrails.
"""

from backend.evolution.confidence import ConfidenceScorer, StrategyStats
from backend.evolution.rules import RuleManager, RulePerformance, RuleValidator
from backend.evolution.reflection import (
    ReflectionType,
    TradeReflectionContext,
    PerformanceContext,
    ReflectionResult,
    ReflectionPromptBuilder,
    ReflectionProcessor,
    ReflectionScheduler,
)
from backend.evolution.guardrails import (
    EvolutionGuardrails,
    GuardrailConfig,
    GuardrailViolation,
    GuardrailCheckResult,
)
from backend.evolution.engine import EvolutionEngine

__all__ = [
    # Confidence
    "ConfidenceScorer",
    "StrategyStats",
    # Rules
    "RuleManager",
    "RulePerformance",
    "RuleValidator",
    # Reflection
    "ReflectionType",
    "TradeReflectionContext",
    "PerformanceContext",
    "ReflectionResult",
    "ReflectionPromptBuilder",
    "ReflectionProcessor",
    "ReflectionScheduler",
    # Guardrails
    "EvolutionGuardrails",
    "GuardrailConfig",
    "GuardrailViolation",
    "GuardrailCheckResult",
    # Engine
    "EvolutionEngine",
]
