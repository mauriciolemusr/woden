"""Add WhatsApp sessions table

Revision ID: 004
Revises: 003
Create Date: 2026-02-01

Creates the whatsapp_sessions table for persisting WhatsApp authentication
state across gateway restarts. Session data is stored encrypted.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create whatsapp_sessions table
    op.create_table(
        "whatsapp_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_number", sa.String(20), nullable=False),
        sa.Column("session_data", sa.Text(), nullable=False),
        sa.Column(
            "connected_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_active", sa.DateTime(timezone=True), nullable=True),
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
        sa.UniqueConstraint("phone_number"),
    )

    # Create indexes for efficient lookups
    op.create_index(
        "ix_whatsapp_sessions_phone_number",
        "whatsapp_sessions",
        ["phone_number"],
    )
    op.create_index(
        "ix_whatsapp_sessions_last_active",
        "whatsapp_sessions",
        ["last_active"],
    )


def downgrade() -> None:
    # Drop indexes
    op.drop_index("ix_whatsapp_sessions_last_active", table_name="whatsapp_sessions")
    op.drop_index("ix_whatsapp_sessions_phone_number", table_name="whatsapp_sessions")

    # Drop table
    op.drop_table("whatsapp_sessions")
