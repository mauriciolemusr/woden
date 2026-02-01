"""
Woden Trading Assistant - Persona ORM Models

SQLAlchemy models for AI trading persona, rules, and evolution tracking.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Boolean, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base, UUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from .persona import PersonaModel


class PersonaModel(Base, UUIDMixin, TimestampMixin):
    """
    AI trading persona configuration.

    Stores the persona's traits, trading style, and version for evolution tracking.
    """

    __tablename__ = "personas"

    version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
        comment="Persona version for evolution tracking",
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    traits: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        comment="Persona traits: {risk_tolerance, patience, aggressiveness, ...}",
    )

    trading_style: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        comment="Trading style config: {preferred_timeframes, strategies, ...}",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    # Relationships
    rules: Mapped[list["TradingRuleModel"]] = relationship(
        "TradingRuleModel",
        back_populates="persona",
        cascade="all, delete-orphan",
    )

    evolution_events: Mapped[list["EvolutionEventModel"]] = relationship(
        "EvolutionEventModel",
        back_populates="persona",
        cascade="all, delete-orphan",
        order_by="desc(EvolutionEventModel.created_at)",
    )


class TradingRuleModel(Base, UUIDMixin, TimestampMixin):
    """
    Trading rule associated with a persona.

    Defines conditions and actions for automated decision-making.
    """

    __tablename__ = "trading_rules"

    persona_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("personas.id", ondelete="CASCADE"),
        nullable=False,
    )

    rule_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Rule type: risk, timing, execution, position, sector",
    )

    condition: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Rule condition expression",
    )

    action: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Action to take when condition is met",
    )

    is_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    # Relationships
    persona: Mapped["PersonaModel"] = relationship(
        "PersonaModel",
        back_populates="rules",
    )


class EvolutionEventModel(Base, UUIDMixin):
    """
    Persona evolution event.

    Records changes to persona traits and rules over time.
    """

    __tablename__ = "evolution_events"

    persona_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("personas.id", ondelete="CASCADE"),
        nullable=False,
    )

    trait_changes: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        comment="Changes made: {trait: {before, after}, ...}",
    )

    trigger_reason: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="What triggered this evolution event",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    # Relationships
    persona: Mapped["PersonaModel"] = relationship(
        "PersonaModel",
        back_populates="evolution_events",
    )
