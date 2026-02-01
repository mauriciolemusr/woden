"""
Woden Trading Assistant - Persona Traits Schema

Defines the data structures for Woden's self-evolving trading persona.
Traits are numerical values (0-1 scale) that influence trading behavior.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, field_validator


class RuleType(str, Enum):
    """Categories of trading rules."""
    RISK = "risk"
    TIMING = "timing"
    EXECUTION = "execution"
    SELECTION = "selection"
    POSITION_SIZING = "position_sizing"


class CommunicationStyle(str, Enum):
    """Communication style preferences."""
    DIRECT = "direct"
    CONVERSATIONAL = "conversational"
    FORMAL = "formal"


class DetailLevel(str, Enum):
    """Level of detail in responses."""
    BRIEF = "brief"
    CONCISE = "concise"
    DETAILED = "detailed"
    VERBOSE = "verbose"


class TradingTimeframe(str, Enum):
    """Preferred trading timeframes."""
    SCALP = "scalp"
    DAY = "day"
    SWING = "swing"


class MarketCap(str, Enum):
    """Market capitalization preferences."""
    SMALL = "small"
    MID = "mid"
    LARGE = "large"
    MEGA = "mega"


class PersonaTraits(BaseModel):
    """
    Core personality traits that influence trading decisions.
    All values are on a 0-1 scale.
    """
    risk_tolerance: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Conservative (0) to aggressive (1) risk profile"
    )
    patience: float = Field(
        default=0.7,
        ge=0.0,
        le=1.0,
        description="Willingness to wait for optimal setups"
    )
    adaptability: float = Field(
        default=0.6,
        ge=0.0,
        le=1.0,
        description="Speed of adjusting to new market conditions"
    )
    confidence_threshold: float = Field(
        default=0.7,
        ge=0.0,
        le=1.0,
        description="Minimum confidence required to propose a trade"
    )
    decisiveness: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description="Speed of making trading decisions"
    )
    discipline: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="Adherence to established rules"
    )

    def apply_change(self, trait_name: str, delta: float) -> "PersonaTraits":
        """Apply a change to a trait, returning a new traits object."""
        if not hasattr(self, trait_name):
            raise ValueError(f"Unknown trait: {trait_name}")

        current_value = getattr(self, trait_name)
        new_value = max(0.0, min(1.0, current_value + delta))

        data = self.model_dump()
        data[trait_name] = new_value
        return PersonaTraits(**data)


class HoldingPeriod(BaseModel):
    """Preferred holding period configuration."""
    min_days: int = Field(default=2, ge=1)
    max_days: int = Field(default=14, ge=1)
    target_days: int = Field(default=5, ge=1)

    @field_validator("max_days")
    @classmethod
    def max_greater_than_min(cls, v: int, info) -> int:
        if "min_days" in info.data and v < info.data["min_days"]:
            raise ValueError("max_days must be >= min_days")
        return v


class TradingStyle(BaseModel):
    """Trading style preferences."""
    preferred_timeframe: TradingTimeframe = TradingTimeframe.SWING
    holding_period: HoldingPeriod = Field(default_factory=HoldingPeriod)
    max_positions: int = Field(default=5, ge=1, le=20)
    position_size_pct: float = Field(
        default=0.05,
        ge=0.01,
        le=0.5,
        description="Default position size as percentage of portfolio"
    )
    preferred_sectors: list[str] = Field(
        default_factory=lambda: ["technology", "healthcare"]
    )
    avoid_sectors: list[str] = Field(
        default_factory=lambda: ["utilities", "real_estate"]
    )
    preferred_market_cap: MarketCap = MarketCap.LARGE
    min_daily_volume: int = Field(
        default=10_000_000,
        ge=0,
        description="Minimum daily dollar volume"
    )


class TradingRule(BaseModel):
    """A single trading rule in the persona."""
    id: str = Field(description="Unique rule identifier")
    text: str = Field(description="Human-readable rule description")
    type: RuleType = Field(description="Category of the rule")
    priority: int = Field(default=1, ge=1, le=5, description="1=highest priority")
    active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    deactivated_at: Optional[datetime] = None
    source: str = Field(
        default="initial",
        description="How this rule was created: initial, reflection, manual"
    )
    performance_impact: Optional[float] = Field(
        default=None,
        description="Measured impact on trading performance (-1 to 1)"
    )


class VoiceSettings(BaseModel):
    """Communication style settings."""
    communication_style: CommunicationStyle = CommunicationStyle.DIRECT
    detail_level: DetailLevel = DetailLevel.CONCISE
    emoji_usage: bool = False
    include_reasoning: bool = True
    include_alternatives: bool = False


class LearningSettings(BaseModel):
    """Settings for self-learning and reflection."""
    reflect_after_every_trade: bool = True
    weekly_reflection_enabled: bool = True
    weekly_reflection_day: str = Field(default="friday")
    weekly_reflection_time: str = Field(default="17:00")
    learn_from_mistakes: bool = True
    track_patterns: bool = True


class Persona(BaseModel):
    """
    Complete persona definition for Woden.
    This is the main model that gets persisted and evolved.
    """
    name: str = Field(default="Woden")
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    traits: PersonaTraits = Field(default_factory=PersonaTraits)
    trading_style: TradingStyle = Field(default_factory=TradingStyle)
    rules: list[TradingRule] = Field(default_factory=list)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    learning: LearningSettings = Field(default_factory=LearningSettings)

    def get_active_rules(self, rule_type: Optional[RuleType] = None) -> list[TradingRule]:
        """Get all active rules, optionally filtered by type."""
        active = [r for r in self.rules if r.active]
        if rule_type:
            active = [r for r in active if r.type == rule_type]
        return sorted(active, key=lambda r: r.priority)

    def get_rule_by_id(self, rule_id: str) -> Optional[TradingRule]:
        """Find a rule by its ID."""
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        return None

    def increment_version(self) -> "Persona":
        """Create a new persona with incremented version."""
        data = self.model_dump()
        data["version"] = self.version + 1
        data["updated_at"] = datetime.utcnow()
        return Persona(**data)


class TraitChange(BaseModel):
    """Records a change to a persona trait."""
    trait_name: str
    old_value: float
    new_value: float
    delta: float
    reason: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    approved: bool = Field(default=False)
    approved_by: Optional[str] = None


class RuleChange(BaseModel):
    """Records a change to persona rules."""
    change_type: str = Field(description="add, modify, deactivate, reactivate")
    rule_id: str
    old_text: Optional[str] = None
    new_text: Optional[str] = None
    reason: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    approved: bool = Field(default=False)
    approved_by: Optional[str] = None


class PersonaEvolutionEvent(BaseModel):
    """Records an evolution event for audit purposes."""
    id: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    persona_version_before: int
    persona_version_after: int
    trigger: str = Field(description="reflection, manual, performance_rollback")
    trait_changes: list[TraitChange] = Field(default_factory=list)
    rule_changes: list[RuleChange] = Field(default_factory=list)
    summary: str
    approved: bool = Field(default=False)
    approved_by: Optional[str] = None
    rolled_back: bool = Field(default=False)
    rollback_reason: Optional[str] = None
