"""Add notification_preferences and trading_sessions tables

Revision ID: 006
Revises: 005
Create Date: 2026-02-01

Creates tables for:
- notification_preferences: User notification channel settings
- trading_sessions: Trading session lifecycle and statistics tracking
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # =========================================================================
    # Notification Preferences Table
    # =========================================================================
    op.create_table(
        "notification_preferences",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # Channel enabled flags
        sa.Column(
            "whatsapp_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "discord_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "telegram_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        # Quiet hours configuration
        sa.Column(
            "quiet_hours_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("quiet_hours_start", sa.Time(), nullable=True),
        sa.Column("quiet_hours_end", sa.Time(), nullable=True),
        # Per-channel settings (JSONB for flexibility)
        sa.Column(
            "whatsapp_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default="{}",
        ),
        sa.Column(
            "discord_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default="{}",
        ),
        sa.Column(
            "telegram_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default="{}",
        ),
        # Notification type preferences
        sa.Column(
            "notify_proposals",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column(
            "notify_fills",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column(
            "notify_stop_triggers",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column(
            "notify_daily_summary",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        # Timestamps
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # =========================================================================
    # Trading Sessions Table
    # =========================================================================
    op.create_table(
        "trading_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # Session timing
        sa.Column(
            "start_time",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "end_time",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        # Trading mode during session
        sa.Column(
            "mode",
            sa.String(20),
            nullable=False,
            server_default="supervised",
        ),
        # Session statistics (JSONB for flexibility)
        sa.Column(
            "stats",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        # Scheduler task execution log (JSONB array)
        sa.Column(
            "tasks_executed",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        # Notes for weekly reflection
        sa.Column("notes", sa.Text(), nullable=True),
        # Timestamps
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # Create indexes for trading_sessions
    op.create_index(
        "ix_trading_sessions_start_time",
        "trading_sessions",
        ["start_time"],
    )
    op.create_index(
        "ix_trading_sessions_mode",
        "trading_sessions",
        ["mode"],
    )
    op.create_index(
        "ix_trading_sessions_end_time",
        "trading_sessions",
        ["end_time"],
    )


def downgrade() -> None:
    # Drop trading_sessions indexes
    op.drop_index("ix_trading_sessions_end_time", table_name="trading_sessions")
    op.drop_index("ix_trading_sessions_mode", table_name="trading_sessions")
    op.drop_index("ix_trading_sessions_start_time", table_name="trading_sessions")

    # Drop tables
    op.drop_table("trading_sessions")
    op.drop_table("notification_preferences")
