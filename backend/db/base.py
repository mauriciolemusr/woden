"""
Woden Trading Assistant - SQLAlchemy Base Models

Provides declarative Base and common mixins for all database models.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


class Base(DeclarativeBase):
    """
    SQLAlchemy declarative base for all Woden models.

    All models should inherit from this base class to ensure
    consistent metadata and configuration.
    """

    type_annotation_map = {
        uuid.UUID: UUID(as_uuid=True),
    }

    @declared_attr.directive
    def __tablename__(cls) -> str:
        """Generate table name from class name (snake_case)."""
        name = cls.__name__
        # Convert CamelCase to snake_case
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.append("_")
                result.append(char.lower())
            else:
                result.append(char)
        return "".join(result)


class UUIDMixin:
    """
    Mixin providing a UUID primary key.

    Adds an 'id' column with UUID type and auto-generated uuid4 default.
    """

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )


class TimestampMixin:
    """
    Mixin providing created_at and updated_at timestamps.

    - created_at: Set automatically on insert via server_default
    - updated_at: Set automatically on insert and update via onupdate
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
