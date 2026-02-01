"""
Woden Trading Assistant - Persona Manager

Manages loading, saving, and modifying the trading persona.
All modifications must go through guardrails before being applied.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable

import yaml

from backend.persona.traits import (
    Persona,
    PersonaTraits,
    TradingStyle,
    TradingRule,
    VoiceSettings,
    LearningSettings,
    HoldingPeriod,
    TraitChange,
    RuleChange,
    PersonaEvolutionEvent,
    RuleType,
    TradingTimeframe,
    MarketCap,
    CommunicationStyle,
    DetailLevel,
)

logger = logging.getLogger(__name__)


class PersonaManager:
    """
    Manages the trading persona lifecycle.

    Responsibilities:
    - Load persona from YAML config or memory
    - Save persona to memory
    - Apply changes with guardrail validation
    - Track evolution events
    """

    def __init__(
        self,
        config_path: Path,
        memory_path: Path,
        snapshot_callback: Optional[Callable[[Persona, str], None]] = None,
    ):
        """
        Initialize the persona manager.

        Args:
            config_path: Path to persona.yaml (initial/default config)
            memory_path: Path to .woden-memory/persona/ (current state)
            snapshot_callback: Optional callback to create snapshots before changes
        """
        self.config_path = config_path
        self.memory_path = memory_path
        self.snapshot_callback = snapshot_callback
        self._persona: Optional[Persona] = None
        self._evolution_history: list[PersonaEvolutionEvent] = []

    @property
    def persona(self) -> Persona:
        """Get the current persona, loading if necessary."""
        if self._persona is None:
            self._persona = self.load()
        return self._persona

    def load(self) -> Persona:
        """
        Load persona from memory or fall back to config.

        Priority:
        1. .woden-memory/persona/current.yaml (evolved state)
        2. config/persona.yaml (initial state)
        """
        current_path = self.memory_path / "current.yaml"

        if current_path.exists():
            logger.info(f"Loading persona from memory: {current_path}")
            return self._load_from_yaml(current_path)

        logger.info(f"Loading initial persona from config: {self.config_path}")
        return self._load_from_yaml(self.config_path)

    def _load_from_yaml(self, path: Path) -> Persona:
        """Load persona from a YAML file."""
        with open(path, "r") as f:
            data = yaml.safe_load(f)

        # Handle nested 'persona' key if present
        if "persona" in data:
            data = data["persona"]

        return self._dict_to_persona(data)

    def _dict_to_persona(self, data: dict) -> Persona:
        """Convert a dictionary to a Persona object."""
        # Parse traits
        traits_data = data.get("traits", {})
        traits = PersonaTraits(**traits_data)

        # Parse trading style
        style_data = data.get("trading_style", {})
        if "holding_period_days" in style_data:
            hp = style_data.pop("holding_period_days")
            style_data["holding_period"] = HoldingPeriod(
                min_days=hp.get("min", 2),
                max_days=hp.get("max", 14),
                target_days=hp.get("target", 5),
            )
        if "preferred_timeframe" in style_data:
            style_data["preferred_timeframe"] = TradingTimeframe(
                style_data["preferred_timeframe"]
            )
        if "preferred_market_cap" in style_data:
            style_data["preferred_market_cap"] = MarketCap(
                style_data["preferred_market_cap"]
            )
        trading_style = TradingStyle(**style_data)

        # Parse rules
        rules = []
        for rule_data in data.get("rules", []):
            if "type" in rule_data:
                rule_data["type"] = RuleType(rule_data["type"])
            if "created_at" in rule_data and isinstance(rule_data["created_at"], str):
                rule_data["created_at"] = datetime.fromisoformat(
                    rule_data["created_at"].replace("Z", "+00:00")
                )
            rules.append(TradingRule(**rule_data))

        # Parse voice settings
        voice_data = data.get("voice", {})
        if "communication_style" in voice_data:
            voice_data["communication_style"] = CommunicationStyle(
                voice_data["communication_style"]
            )
        if "detail_level" in voice_data:
            voice_data["detail_level"] = DetailLevel(voice_data["detail_level"])
        voice = VoiceSettings(**voice_data)

        # Parse learning settings
        learning_data = data.get("learning", {})
        learning = LearningSettings(**learning_data)

        # Parse timestamps
        created_at = data.get("created_at")
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        elif created_at is None:
            created_at = datetime.utcnow()

        return Persona(
            name=data.get("name", "Woden"),
            version=data.get("version", 1),
            created_at=created_at,
            updated_at=datetime.utcnow(),
            traits=traits,
            trading_style=trading_style,
            rules=rules,
            voice=voice,
            learning=learning,
        )

    def save(self, persona: Optional[Persona] = None) -> None:
        """
        Save the current persona to memory.

        Args:
            persona: Persona to save, or current if None
        """
        persona = persona or self._persona
        if persona is None:
            raise ValueError("No persona to save")

        # Ensure directory exists
        self.memory_path.mkdir(parents=True, exist_ok=True)

        current_path = self.memory_path / "current.yaml"
        data = self._persona_to_dict(persona)

        with open(current_path, "w") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)

        logger.info(f"Saved persona v{persona.version} to {current_path}")

    def _persona_to_dict(self, persona: Persona) -> dict:
        """Convert a Persona to a dictionary for YAML serialization."""
        return {
            "persona": {
                "name": persona.name,
                "version": persona.version,
                "created_at": persona.created_at.isoformat(),
                "updated_at": persona.updated_at.isoformat(),
                "traits": persona.traits.model_dump(),
                "trading_style": {
                    "preferred_timeframe": persona.trading_style.preferred_timeframe.value,
                    "holding_period_days": {
                        "min": persona.trading_style.holding_period.min_days,
                        "max": persona.trading_style.holding_period.max_days,
                        "target": persona.trading_style.holding_period.target_days,
                    },
                    "max_positions": persona.trading_style.max_positions,
                    "position_size_pct": persona.trading_style.position_size_pct,
                    "preferred_sectors": persona.trading_style.preferred_sectors,
                    "avoid_sectors": persona.trading_style.avoid_sectors,
                    "preferred_market_cap": persona.trading_style.preferred_market_cap.value,
                    "min_daily_volume": persona.trading_style.min_daily_volume,
                },
                "rules": [
                    {
                        "id": r.id,
                        "text": r.text,
                        "type": r.type.value,
                        "priority": r.priority,
                        "active": r.active,
                        "created_at": r.created_at.isoformat(),
                        "source": r.source,
                    }
                    for r in persona.rules
                ],
                "voice": {
                    "communication_style": persona.voice.communication_style.value,
                    "detail_level": persona.voice.detail_level.value,
                    "emoji_usage": persona.voice.emoji_usage,
                    "include_reasoning": persona.voice.include_reasoning,
                    "include_alternatives": persona.voice.include_alternatives,
                },
                "learning": persona.learning.model_dump(),
            }
        }

    def apply_trait_change(
        self,
        trait_name: str,
        delta: float,
        reason: str,
        approved: bool = False,
        approved_by: Optional[str] = None,
    ) -> TraitChange:
        """
        Apply a change to a persona trait.

        Note: This does NOT check guardrails - caller must verify first!

        Args:
            trait_name: Name of the trait to change
            delta: Amount to change (can be negative)
            reason: Why this change is being made
            approved: Whether change was human-approved
            approved_by: Who approved the change

        Returns:
            TraitChange record
        """
        old_value = getattr(self.persona.traits, trait_name)
        new_traits = self.persona.traits.apply_change(trait_name, delta)
        new_value = getattr(new_traits, trait_name)

        change = TraitChange(
            trait_name=trait_name,
            old_value=old_value,
            new_value=new_value,
            delta=new_value - old_value,
            reason=reason,
            approved=approved,
            approved_by=approved_by,
        )

        # Snapshot before change
        if self.snapshot_callback:
            self.snapshot_callback(self.persona, f"Before trait change: {trait_name}")

        # Apply change
        self._persona = Persona(
            name=self.persona.name,
            version=self.persona.version + 1,
            created_at=self.persona.created_at,
            updated_at=datetime.utcnow(),
            traits=new_traits,
            trading_style=self.persona.trading_style,
            rules=self.persona.rules,
            voice=self.persona.voice,
            learning=self.persona.learning,
        )

        self.save()
        logger.info(
            f"Applied trait change: {trait_name} {old_value:.3f} -> {new_value:.3f}"
        )

        return change

    def add_rule(
        self,
        rule_id: str,
        text: str,
        rule_type: RuleType,
        priority: int = 2,
        reason: str = "",
        approved: bool = False,
        approved_by: Optional[str] = None,
    ) -> RuleChange:
        """
        Add a new rule to the persona.

        Args:
            rule_id: Unique identifier for the rule
            text: Human-readable rule description
            rule_type: Category of the rule
            priority: Priority level (1=highest)
            reason: Why this rule is being added
            approved: Whether change was human-approved
            approved_by: Who approved the change

        Returns:
            RuleChange record
        """
        # Check for duplicate ID
        if self.persona.get_rule_by_id(rule_id):
            raise ValueError(f"Rule with ID {rule_id} already exists")

        rule = TradingRule(
            id=rule_id,
            text=text,
            type=rule_type,
            priority=priority,
            source="reflection" if not approved else "manual",
        )

        change = RuleChange(
            change_type="add",
            rule_id=rule_id,
            new_text=text,
            reason=reason,
            approved=approved,
            approved_by=approved_by,
        )

        # Snapshot before change
        if self.snapshot_callback:
            self.snapshot_callback(self.persona, f"Before adding rule: {rule_id}")

        # Apply change
        new_rules = self.persona.rules + [rule]
        self._persona = Persona(
            name=self.persona.name,
            version=self.persona.version + 1,
            created_at=self.persona.created_at,
            updated_at=datetime.utcnow(),
            traits=self.persona.traits,
            trading_style=self.persona.trading_style,
            rules=new_rules,
            voice=self.persona.voice,
            learning=self.persona.learning,
        )

        self.save()
        logger.info(f"Added rule: {rule_id}")

        return change

    def deactivate_rule(
        self,
        rule_id: str,
        reason: str,
        approved: bool = False,
        approved_by: Optional[str] = None,
    ) -> RuleChange:
        """
        Deactivate a rule (soft delete).

        Args:
            rule_id: ID of the rule to deactivate
            reason: Why this rule is being deactivated
            approved: Whether change was human-approved
            approved_by: Who approved the change

        Returns:
            RuleChange record
        """
        rule = self.persona.get_rule_by_id(rule_id)
        if rule is None:
            raise ValueError(f"Rule {rule_id} not found")

        if not rule.active:
            raise ValueError(f"Rule {rule_id} is already inactive")

        change = RuleChange(
            change_type="deactivate",
            rule_id=rule_id,
            old_text=rule.text,
            reason=reason,
            approved=approved,
            approved_by=approved_by,
        )

        # Snapshot before change
        if self.snapshot_callback:
            self.snapshot_callback(self.persona, f"Before deactivating rule: {rule_id}")

        # Apply change
        new_rules = []
        for r in self.persona.rules:
            if r.id == rule_id:
                r = TradingRule(
                    id=r.id,
                    text=r.text,
                    type=r.type,
                    priority=r.priority,
                    active=False,
                    created_at=r.created_at,
                    deactivated_at=datetime.utcnow(),
                    source=r.source,
                    performance_impact=r.performance_impact,
                )
            new_rules.append(r)

        self._persona = Persona(
            name=self.persona.name,
            version=self.persona.version + 1,
            created_at=self.persona.created_at,
            updated_at=datetime.utcnow(),
            traits=self.persona.traits,
            trading_style=self.persona.trading_style,
            rules=new_rules,
            voice=self.persona.voice,
            learning=self.persona.learning,
        )

        self.save()
        logger.info(f"Deactivated rule: {rule_id}")

        return change

    def modify_rule(
        self,
        rule_id: str,
        new_text: str,
        reason: str,
        approved: bool = False,
        approved_by: Optional[str] = None,
    ) -> RuleChange:
        """
        Modify an existing rule's text.

        Args:
            rule_id: ID of the rule to modify
            new_text: New rule text
            reason: Why this rule is being modified
            approved: Whether change was human-approved
            approved_by: Who approved the change

        Returns:
            RuleChange record
        """
        rule = self.persona.get_rule_by_id(rule_id)
        if rule is None:
            raise ValueError(f"Rule {rule_id} not found")

        change = RuleChange(
            change_type="modify",
            rule_id=rule_id,
            old_text=rule.text,
            new_text=new_text,
            reason=reason,
            approved=approved,
            approved_by=approved_by,
        )

        # Snapshot before change
        if self.snapshot_callback:
            self.snapshot_callback(self.persona, f"Before modifying rule: {rule_id}")

        # Apply change
        new_rules = []
        for r in self.persona.rules:
            if r.id == rule_id:
                r = TradingRule(
                    id=r.id,
                    text=new_text,
                    type=r.type,
                    priority=r.priority,
                    active=r.active,
                    created_at=r.created_at,
                    deactivated_at=r.deactivated_at,
                    source="modified",
                    performance_impact=r.performance_impact,
                )
            new_rules.append(r)

        self._persona = Persona(
            name=self.persona.name,
            version=self.persona.version + 1,
            created_at=self.persona.created_at,
            updated_at=datetime.utcnow(),
            traits=self.persona.traits,
            trading_style=self.persona.trading_style,
            rules=new_rules,
            voice=self.persona.voice,
            learning=self.persona.learning,
        )

        self.save()
        logger.info(f"Modified rule: {rule_id}")

        return change

    def rollback_to_version(self, version: int) -> bool:
        """
        Rollback to a previous persona version from snapshots.

        Args:
            version: Version number to rollback to

        Returns:
            True if rollback was successful
        """
        snapshot_path = self.memory_path / f"snapshot_v{version}.yaml"
        if not snapshot_path.exists():
            logger.error(f"Snapshot for version {version} not found")
            return False

        # Snapshot current state before rollback
        if self.snapshot_callback:
            self.snapshot_callback(
                self.persona, f"Before rollback from v{self.persona.version} to v{version}"
            )

        self._persona = self._load_from_yaml(snapshot_path)
        self.save()
        logger.info(f"Rolled back to version {version}")
        return True

    def get_trait_value(self, trait_name: str) -> float:
        """Get the current value of a trait."""
        return getattr(self.persona.traits, trait_name)

    def get_rules_by_type(self, rule_type: RuleType) -> list[TradingRule]:
        """Get all active rules of a specific type."""
        return self.persona.get_active_rules(rule_type)

    def get_rules_summary(self) -> str:
        """Get a human-readable summary of active rules."""
        active_rules = self.persona.get_active_rules()
        lines = [f"Active Trading Rules ({len(active_rules)}):"]
        for rule in active_rules:
            lines.append(f"  [{rule.type.value}] {rule.text}")
        return "\n".join(lines)
