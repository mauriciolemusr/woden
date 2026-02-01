"""
Woden Trading Assistant - Persona Router API

REST API endpoints for persona management and trading rules.
"""
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
import logging
import uuid

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel, Field

from backend.config import ConfigManager
from backend.persona.manager import PersonaManager
from backend.persona.traits import (
    Persona,
    PersonaTraits,
    TradingStyle,
    TradingRule,
    VoiceSettings,
    LearningSettings,
    RuleType,
    TradingTimeframe,
    MarketCap,
    CommunicationStyle,
    DetailLevel,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/persona", tags=["persona"])


# Response Models
class TraitsResponse(BaseModel):
    """Persona traits response."""
    risk_tolerance: float
    patience: float
    adaptability: float
    confidence_threshold: float
    decisiveness: float
    discipline: float


class TradingStyleResponse(BaseModel):
    """Trading style response."""
    preferred_timeframe: str
    holding_period_min_days: int
    holding_period_max_days: int
    holding_period_target_days: int
    max_positions: int
    position_size_pct: float
    preferred_sectors: list[str]
    avoid_sectors: list[str]
    preferred_market_cap: str
    min_daily_volume: int


class RuleResponse(BaseModel):
    """Trading rule response."""
    id: str
    text: str
    type: str
    priority: int
    active: bool
    created_at: datetime
    deactivated_at: Optional[datetime] = None
    source: str
    performance_impact: Optional[float] = None

    @classmethod
    def from_rule(cls, rule: TradingRule) -> "RuleResponse":
        return cls(
            id=rule.id,
            text=rule.text,
            type=rule.type.value,
            priority=rule.priority,
            active=rule.active,
            created_at=rule.created_at,
            deactivated_at=rule.deactivated_at,
            source=rule.source,
            performance_impact=rule.performance_impact,
        )


class VoiceResponse(BaseModel):
    """Voice settings response."""
    communication_style: str
    detail_level: str
    emoji_usage: bool
    include_reasoning: bool
    include_alternatives: bool


class LearningResponse(BaseModel):
    """Learning settings response."""
    reflect_after_every_trade: bool
    weekly_reflection_enabled: bool
    weekly_reflection_day: str
    weekly_reflection_time: str
    learn_from_mistakes: bool
    track_patterns: bool


class PersonaResponse(BaseModel):
    """Full persona response."""
    name: str
    version: int
    created_at: datetime
    updated_at: datetime
    traits: TraitsResponse
    trading_style: TradingStyleResponse
    rules: list[RuleResponse]
    voice: VoiceResponse
    learning: LearningResponse
    active_rules_count: int
    total_rules_count: int

    @classmethod
    def from_persona(cls, persona: Persona) -> "PersonaResponse":
        return cls(
            name=persona.name,
            version=persona.version,
            created_at=persona.created_at,
            updated_at=persona.updated_at,
            traits=TraitsResponse(
                risk_tolerance=persona.traits.risk_tolerance,
                patience=persona.traits.patience,
                adaptability=persona.traits.adaptability,
                confidence_threshold=persona.traits.confidence_threshold,
                decisiveness=persona.traits.decisiveness,
                discipline=persona.traits.discipline,
            ),
            trading_style=TradingStyleResponse(
                preferred_timeframe=persona.trading_style.preferred_timeframe.value,
                holding_period_min_days=persona.trading_style.holding_period.min_days,
                holding_period_max_days=persona.trading_style.holding_period.max_days,
                holding_period_target_days=persona.trading_style.holding_period.target_days,
                max_positions=persona.trading_style.max_positions,
                position_size_pct=persona.trading_style.position_size_pct,
                preferred_sectors=persona.trading_style.preferred_sectors,
                avoid_sectors=persona.trading_style.avoid_sectors,
                preferred_market_cap=persona.trading_style.preferred_market_cap.value,
                min_daily_volume=persona.trading_style.min_daily_volume,
            ),
            rules=[RuleResponse.from_rule(r) for r in persona.rules],
            voice=VoiceResponse(
                communication_style=persona.voice.communication_style.value,
                detail_level=persona.voice.detail_level.value,
                emoji_usage=persona.voice.emoji_usage,
                include_reasoning=persona.voice.include_reasoning,
                include_alternatives=persona.voice.include_alternatives,
            ),
            learning=LearningResponse(
                reflect_after_every_trade=persona.learning.reflect_after_every_trade,
                weekly_reflection_enabled=persona.learning.weekly_reflection_enabled,
                weekly_reflection_day=persona.learning.weekly_reflection_day,
                weekly_reflection_time=persona.learning.weekly_reflection_time,
                learn_from_mistakes=persona.learning.learn_from_mistakes,
                track_patterns=persona.learning.track_patterns,
            ),
            active_rules_count=len([r for r in persona.rules if r.active]),
            total_rules_count=len(persona.rules),
        )


class RuleListResponse(BaseModel):
    """Response containing list of rules."""
    rules: list[RuleResponse]
    total: int
    active_count: int


# Request Models
class CreateRuleRequest(BaseModel):
    """Request to create a new trading rule."""
    id: Optional[str] = Field(None, description="Rule ID (auto-generated if not provided)")
    text: str = Field(..., min_length=5, max_length=500, description="Rule description")
    type: RuleType = Field(..., description="Rule category")
    priority: int = Field(default=2, ge=1, le=5, description="Priority (1=highest)")


class UpdateRuleRequest(BaseModel):
    """Request to update a trading rule."""
    text: Optional[str] = Field(None, min_length=5, max_length=500)
    priority: Optional[int] = Field(None, ge=1, le=5)
    active: Optional[bool] = None


# Dependency injection
_persona_manager: Optional[PersonaManager] = None


def get_persona_manager() -> PersonaManager:
    """Get the persona manager instance."""
    global _persona_manager
    if _persona_manager is None:
        config = ConfigManager()
        config_path = Path("config/persona.yaml")
        memory_path = config.get_memory_path() / "persona"
        _persona_manager = PersonaManager(config_path, memory_path)
    return _persona_manager


# Endpoints
@router.get("", response_model=PersonaResponse)
async def get_persona(
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """
    Get current persona data for strategy page.

    Returns the complete persona including traits, trading style, rules, and settings.
    """
    persona = persona_manager.persona
    return PersonaResponse.from_persona(persona)


@router.get("/traits", response_model=TraitsResponse)
async def get_traits(
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """Get persona traits only."""
    traits = persona_manager.persona.traits
    return TraitsResponse(
        risk_tolerance=traits.risk_tolerance,
        patience=traits.patience,
        adaptability=traits.adaptability,
        confidence_threshold=traits.confidence_threshold,
        decisiveness=traits.decisiveness,
        discipline=traits.discipline,
    )


@router.get("/trading-style", response_model=TradingStyleResponse)
async def get_trading_style(
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """Get trading style configuration."""
    style = persona_manager.persona.trading_style
    return TradingStyleResponse(
        preferred_timeframe=style.preferred_timeframe.value,
        holding_period_min_days=style.holding_period.min_days,
        holding_period_max_days=style.holding_period.max_days,
        holding_period_target_days=style.holding_period.target_days,
        max_positions=style.max_positions,
        position_size_pct=style.position_size_pct,
        preferred_sectors=style.preferred_sectors,
        avoid_sectors=style.avoid_sectors,
        preferred_market_cap=style.preferred_market_cap.value,
        min_daily_volume=style.min_daily_volume,
    )


# === CRUD endpoints for trading rules ===

@router.get("/rules", response_model=RuleListResponse)
async def list_rules(
    rule_type: Optional[RuleType] = Query(None, description="Filter by rule type"),
    active_only: bool = Query(False, description="Only return active rules"),
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """
    List all trading rules.

    Can filter by type and active status.
    """
    persona = persona_manager.persona
    rules = persona.rules

    # Apply filters
    if active_only:
        rules = [r for r in rules if r.active]
    if rule_type:
        rules = [r for r in rules if r.type == rule_type]

    # Sort by priority
    rules = sorted(rules, key=lambda r: (r.priority, r.created_at))

    return RuleListResponse(
        rules=[RuleResponse.from_rule(r) for r in rules],
        total=len(rules),
        active_count=len([r for r in rules if r.active]),
    )


@router.get("/rules/{rule_id}", response_model=RuleResponse)
async def get_rule(
    rule_id: str,
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """Get a specific rule by ID."""
    rule = persona_manager.persona.get_rule_by_id(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found")

    return RuleResponse.from_rule(rule)


@router.post("/rules", response_model=RuleResponse, status_code=201)
async def create_rule(
    request: CreateRuleRequest,
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """
    Create a new trading rule.

    The rule will be added to the persona and saved.
    """
    # Generate ID if not provided
    rule_id = request.id or f"rule_{uuid.uuid4().hex[:8]}"

    # Check for duplicate ID
    if persona_manager.persona.get_rule_by_id(rule_id):
        raise HTTPException(
            status_code=409,
            detail=f"Rule with ID '{rule_id}' already exists"
        )

    try:
        change = persona_manager.add_rule(
            rule_id=rule_id,
            text=request.text,
            rule_type=request.type,
            priority=request.priority,
            reason="Created via API",
            approved=True,
            approved_by="api",
        )

        # Get the newly created rule
        rule = persona_manager.persona.get_rule_by_id(rule_id)
        if rule is None:
            raise HTTPException(status_code=500, detail="Failed to create rule")

        logger.info(f"Created rule {rule_id}: {request.text[:50]}...")

        return RuleResponse.from_rule(rule)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/rules/{rule_id}", response_model=RuleResponse)
async def update_rule(
    rule_id: str,
    request: UpdateRuleRequest,
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """
    Update an existing trading rule.

    Can update text, priority, or active status.
    """
    rule = persona_manager.persona.get_rule_by_id(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found")

    try:
        # Handle text update
        if request.text and request.text != rule.text:
            persona_manager.modify_rule(
                rule_id=rule_id,
                new_text=request.text,
                reason="Modified via API",
                approved=True,
                approved_by="api",
            )

        # Handle active status change
        if request.active is not None and request.active != rule.active:
            if not request.active:
                persona_manager.deactivate_rule(
                    rule_id=rule_id,
                    reason="Deactivated via API",
                    approved=True,
                    approved_by="api",
                )
            else:
                # Reactivate rule (need to modify persona directly)
                new_rules = []
                for r in persona_manager.persona.rules:
                    if r.id == rule_id:
                        r = TradingRule(
                            id=r.id,
                            text=r.text,
                            type=r.type,
                            priority=r.priority,
                            active=True,
                            created_at=r.created_at,
                            deactivated_at=None,
                            source=r.source,
                            performance_impact=r.performance_impact,
                        )
                    new_rules.append(r)
                persona_manager._persona = Persona(
                    name=persona_manager.persona.name,
                    version=persona_manager.persona.version + 1,
                    created_at=persona_manager.persona.created_at,
                    updated_at=datetime.utcnow(),
                    traits=persona_manager.persona.traits,
                    trading_style=persona_manager.persona.trading_style,
                    rules=new_rules,
                    voice=persona_manager.persona.voice,
                    learning=persona_manager.persona.learning,
                )
                persona_manager.save()

        # Handle priority update (modify persona directly if priority changed)
        if request.priority is not None and request.priority != rule.priority:
            new_rules = []
            for r in persona_manager.persona.rules:
                if r.id == rule_id:
                    r = TradingRule(
                        id=r.id,
                        text=r.text,
                        type=r.type,
                        priority=request.priority,
                        active=r.active,
                        created_at=r.created_at,
                        deactivated_at=r.deactivated_at,
                        source=r.source,
                        performance_impact=r.performance_impact,
                    )
                new_rules.append(r)
            persona_manager._persona = Persona(
                name=persona_manager.persona.name,
                version=persona_manager.persona.version + 1,
                created_at=persona_manager.persona.created_at,
                updated_at=datetime.utcnow(),
                traits=persona_manager.persona.traits,
                trading_style=persona_manager.persona.trading_style,
                rules=new_rules,
                voice=persona_manager.persona.voice,
                learning=persona_manager.persona.learning,
            )
            persona_manager.save()

        # Get updated rule
        updated_rule = persona_manager.persona.get_rule_by_id(rule_id)
        if updated_rule is None:
            raise HTTPException(status_code=500, detail="Failed to update rule")

        logger.info(f"Updated rule {rule_id}")

        return RuleResponse.from_rule(updated_rule)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/rules/{rule_id}")
async def delete_rule(
    rule_id: str,
    permanent: bool = Query(False, description="Permanently remove instead of deactivate"),
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """
    Delete a trading rule.

    By default, rules are deactivated (soft delete). Use permanent=true for hard delete.
    """
    rule = persona_manager.persona.get_rule_by_id(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found")

    if permanent:
        # Hard delete - remove from list
        new_rules = [r for r in persona_manager.persona.rules if r.id != rule_id]
        persona_manager._persona = Persona(
            name=persona_manager.persona.name,
            version=persona_manager.persona.version + 1,
            created_at=persona_manager.persona.created_at,
            updated_at=datetime.utcnow(),
            traits=persona_manager.persona.traits,
            trading_style=persona_manager.persona.trading_style,
            rules=new_rules,
            voice=persona_manager.persona.voice,
            learning=persona_manager.persona.learning,
        )
        persona_manager.save()
        logger.info(f"Permanently deleted rule {rule_id}")
        return {"message": "Rule permanently deleted", "rule_id": rule_id}
    else:
        # Soft delete - deactivate
        if not rule.active:
            return {"message": "Rule already inactive", "rule_id": rule_id}

        try:
            persona_manager.deactivate_rule(
                rule_id=rule_id,
                reason="Deleted via API",
                approved=True,
                approved_by="api",
            )
            logger.info(f"Deactivated rule {rule_id}")
            return {"message": "Rule deactivated", "rule_id": rule_id}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))


@router.get("/rules/summary/text")
async def get_rules_summary(
    persona_manager: PersonaManager = Depends(get_persona_manager),
):
    """Get a human-readable summary of active rules."""
    summary = persona_manager.get_rules_summary()
    return {"summary": summary}
