"""Add Woden memory system tables

Revision ID: 005
Revises: 002
Create Date: 2026-02-01

Creates tables for Woden's memory system:
- trading_memories: Long-term persistent facts, decisions, and patterns
- daily_trading_logs: Session-scoped daily notes with pre-compaction pattern

Includes pgvector support for semantic search capabilities.
Note: pgvector extension must be installed separately if not available.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Try to create pgvector extension if available
    # This is optional - the system will work without it using JSONB embeddings
    # Use a savepoint so that a failure doesn't abort the entire transaction
    conn = op.get_bind()
    conn.execute(sa.text("SAVEPOINT pgvector_check"))
    try:
        conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(sa.text("RELEASE SAVEPOINT pgvector_check"))
    except Exception:
        conn.execute(sa.text("ROLLBACK TO SAVEPOINT pgvector_check"))

    # =========================================================================
    # Trading Memories Table - Long-term persistent memory
    # =========================================================================
    op.create_table(
        "trading_memories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # Category for organizing memories
        sa.Column("category", sa.String(50), nullable=False),
        # Main content of the memory
        sa.Column("content", sa.Text(), nullable=False),
        # Summary for quick lookup
        sa.Column("summary", sa.String(500), nullable=True),
        # Optional symbol association
        sa.Column("symbol", sa.String(20), nullable=True),
        # Additional metadata
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Importance score (0.0 - 1.0)
        sa.Column("importance", sa.Float(), nullable=False, server_default="0.5"),
        # Embedding vector for semantic search (JSONB array fallback)
        sa.Column("embedding", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Last access time for LRU-style management
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        # Optional reference to related trade
        sa.Column("trade_id", postgresql.UUID(as_uuid=True), nullable=True),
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

    # Indexes for efficient queries
    op.create_index("ix_trading_memories_category", "trading_memories", ["category"])
    op.create_index("ix_trading_memories_symbol", "trading_memories", ["symbol"])
    op.create_index("ix_trading_memories_trade_id", "trading_memories", ["trade_id"])
    op.create_index("ix_trading_memories_importance", "trading_memories", ["importance"])
    op.create_index(
        "ix_trading_memories_category_created",
        "trading_memories",
        ["category", "created_at"],
    )

    # =========================================================================
    # Daily Trading Logs Table - Session-scoped daily notes
    # =========================================================================
    op.create_table(
        "daily_trading_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        # Date for this log (one per day)
        sa.Column("log_date", sa.Date(), nullable=False, unique=True),
        # Array of log entries (JSONB)
        sa.Column(
            "entries",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        # AI-generated summary
        sa.Column("summary", sa.Text(), nullable=True),
        # Key insights extracted from the day
        sa.Column("key_insights", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Trading statistics for the day
        sa.Column("stats", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Market conditions observed
        sa.Column("market_conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Trading mode used
        sa.Column("trading_mode", sa.String(20), nullable=False, server_default="supervised"),
        # Whether this log has been finalized
        sa.Column("is_finalized", sa.Boolean(), nullable=False, server_default="false"),
        # When the log was finalized
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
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

    # Indexes for efficient queries
    op.create_index("ix_daily_trading_logs_date", "daily_trading_logs", ["log_date"])
    op.create_index("ix_daily_trading_logs_finalized", "daily_trading_logs", ["is_finalized"])
    op.create_index(
        "ix_daily_trading_logs_date_finalized",
        "daily_trading_logs",
        ["log_date", "is_finalized"],
    )


def downgrade() -> None:
    # Drop daily_trading_logs table and indexes
    op.drop_index("ix_daily_trading_logs_date_finalized", table_name="daily_trading_logs")
    op.drop_index("ix_daily_trading_logs_finalized", table_name="daily_trading_logs")
    op.drop_index("ix_daily_trading_logs_date", table_name="daily_trading_logs")
    op.drop_table("daily_trading_logs")

    # Drop trading_memories table and indexes
    op.drop_index("ix_trading_memories_category_created", table_name="trading_memories")
    op.drop_index("ix_trading_memories_importance", table_name="trading_memories")
    op.drop_index("ix_trading_memories_trade_id", table_name="trading_memories")
    op.drop_index("ix_trading_memories_symbol", table_name="trading_memories")
    op.drop_index("ix_trading_memories_category", table_name="trading_memories")
    op.drop_table("trading_memories")

    # Note: We don't drop the vector extension as it may be used by other tables
