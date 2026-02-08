"""Add conversation_messages table

Revision ID: 007
Revises: 006
Create Date: 2026-02-08

Creates table for the conversation feed:
- conversation_messages: All messages between user, assistant, tools, and system
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # Session grouping
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        # Role: user, assistant, system, tool
        sa.Column("role", sa.String(20), nullable=False),
        # Message content (nullable for tool_call messages with no text)
        sa.Column("content", sa.Text(), nullable=True),
        # Message type: chat, tool_call, tool_result, system_event, trade_proposal, heartbeat
        sa.Column("message_type", sa.String(30), nullable=False),
        # Tool call data
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        # Flexible metadata
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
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

    # Indexes
    op.create_index(
        "ix_conversation_messages_session_id",
        "conversation_messages",
        ["session_id"],
    )
    op.create_index(
        "ix_conversation_messages_message_type",
        "conversation_messages",
        ["message_type"],
    )
    op.create_index(
        "ix_conversation_messages_session_created",
        "conversation_messages",
        ["session_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversation_messages_session_created", table_name="conversation_messages")
    op.drop_index("ix_conversation_messages_message_type", table_name="conversation_messages")
    op.drop_index("ix_conversation_messages_session_id", table_name="conversation_messages")
    op.drop_table("conversation_messages")
