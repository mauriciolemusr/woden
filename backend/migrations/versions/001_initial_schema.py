"""Initial schema with all tables

Revision ID: 001
Revises:
Create Date: 2026-02-01

Creates all initial tables for the Woden Trading Assistant:
- trade_proposals, trade_entries: Trade lifecycle tracking
- orders, order_fills: Order execution tracking
- positions, stop_monitors: Position and risk management
- watchlists, watchlist_items, quotes: Market data
- patterns, mistakes: Learning and pattern recognition
- personas, trading_rules, evolution_events: AI persona management
- log_entries: System logging (renamed from 'logs')
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types
    op.execute("CREATE TYPE pattern_type AS ENUM ('technical', 'behavioral', 'seasonal', 'fundamental', 'correlation')")
    op.execute("CREATE TYPE mistake_category AS ENUM ('entry_timing', 'exit_timing', 'position_sizing', 'risk_management', 'emotional', 'analysis', 'execution')")
    op.execute("CREATE TYPE mistake_severity AS ENUM ('low', 'medium', 'high', 'critical')")
    op.execute("CREATE TYPE log_level AS ENUM ('debug', 'info', 'warning', 'error', 'critical')")

    # =====================================================================
    # Trade Proposals Table
    # =====================================================================
    op.create_table(
        "trade_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("side", sa.String(20), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("stop_loss", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("take_profit", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("rationale", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="proposed"),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trade_proposals_symbol", "trade_proposals", ["symbol"])
    op.create_index("ix_trade_proposals_status", "trade_proposals", ["status"])
    op.create_index("ix_trade_proposals_fingerprint", "trade_proposals", ["fingerprint"])

    # =====================================================================
    # Trade Entries Table
    # =====================================================================
    op.create_table(
        "trade_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actual_entry_price", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("actual_quantity", sa.Integer(), nullable=False),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["proposal_id"], ["trade_proposals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trade_entries_proposal_id", "trade_entries", ["proposal_id"])

    # =====================================================================
    # Orders Table
    # =====================================================================
    op.create_table(
        "orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("broker_order_id", sa.String(100), nullable=True),
        sa.Column("order_type", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="submitted"),
        sa.Column("limit_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["proposal_id"], ["trade_proposals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_orders_proposal_id", "orders", ["proposal_id"])
    op.create_index("ix_orders_broker_order_id", "orders", ["broker_order_id"])
    op.create_index("ix_orders_status", "orders", ["status"])

    # =====================================================================
    # Order Fills Table
    # =====================================================================
    op.create_table(
        "order_fills",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filled_qty", sa.Integer(), nullable=False),
        sa.Column("fill_price", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("commission", sa.Numeric(precision=10, scale=4), nullable=False, server_default="0"),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_fills_order_id", "order_fills", ["order_id"])

    # =====================================================================
    # Positions Table
    # =====================================================================
    op.create_table(
        "positions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("current_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("unrealized_pnl", sa.Numeric(precision=12, scale=4), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_positions_symbol", "positions", ["symbol"])
    op.create_index("ix_positions_status", "positions", ["status"])

    # =====================================================================
    # Stop Monitors Table
    # =====================================================================
    op.create_table(
        "stop_monitors",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("position_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("stop_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("take_profit_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("trailing_stop_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.ForeignKeyConstraint(["position_id"], ["positions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id"),
    )
    op.create_index("ix_stop_monitors_position_id", "stop_monitors", ["position_id"])

    # =====================================================================
    # Watchlists Table
    # =====================================================================
    op.create_table(
        "watchlists",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # =====================================================================
    # Watchlist Items Table
    # =====================================================================
    op.create_table(
        "watchlist_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("watchlist_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("alert_prices", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["watchlist_id"], ["watchlists.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    # =====================================================================
    # Quotes Table
    # =====================================================================
    op.create_table(
        "quotes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("last_price", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("bid", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("ask", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol"),
    )
    op.create_index("ix_quotes_symbol", "quotes", ["symbol"])
    op.create_index("ix_quotes_timestamp", "quotes", ["timestamp"])

    # =====================================================================
    # Patterns Table
    # =====================================================================
    op.create_table(
        "patterns",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("type", postgresql.ENUM("technical", "behavioral", "seasonal", "fundamental", "correlation", name="pattern_type", create_type=False), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("significance", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patterns_symbol", "patterns", ["symbol"])
    op.create_index("ix_patterns_detected_at", "patterns", ["detected_at"])

    # =====================================================================
    # Mistakes Table
    # =====================================================================
    op.create_table(
        "mistakes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trade_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("category", postgresql.ENUM("entry_timing", "exit_timing", "position_sizing", "risk_management", "emotional", "analysis", "execution", name="mistake_category", create_type=False), nullable=False),
        sa.Column("severity", postgresql.ENUM("low", "medium", "high", "critical", name="mistake_severity", create_type=False), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("lesson_learned", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # =====================================================================
    # Personas Table
    # =====================================================================
    op.create_table(
        "personas",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("traits", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("trading_style", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # =====================================================================
    # Trading Rules Table
    # =====================================================================
    op.create_table(
        "trading_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("persona_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_type", sa.String(50), nullable=False),
        sa.Column("condition", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["persona_id"], ["personas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    # =====================================================================
    # Evolution Events Table
    # =====================================================================
    op.create_table(
        "evolution_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("persona_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trait_changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("trigger_reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["persona_id"], ["personas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evolution_events_created_at", "evolution_events", ["created_at"])

    # =====================================================================
    # Log Entries Table (renamed from 'logs')
    # =====================================================================
    op.create_table(
        "log_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("level", postgresql.ENUM("debug", "info", "warning", "error", "critical", name="log_level", create_type=False), nullable=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_log_entries_timestamp", "log_entries", ["timestamp"])
    op.create_index("ix_log_entries_level_timestamp", "log_entries", ["level", "timestamp"])
    op.create_index("ix_log_entries_category_timestamp", "log_entries", ["category", "timestamp"])


def downgrade() -> None:
    # Drop tables in reverse order (respecting foreign key constraints)
    op.drop_table("log_entries")
    op.drop_table("evolution_events")
    op.drop_table("trading_rules")
    op.drop_table("personas")
    op.drop_table("mistakes")
    op.drop_table("patterns")
    op.drop_table("quotes")
    op.drop_table("watchlist_items")
    op.drop_table("watchlists")
    op.drop_table("stop_monitors")
    op.drop_table("positions")
    op.drop_table("order_fills")
    op.drop_table("orders")
    op.drop_table("trade_entries")
    op.drop_table("trade_proposals")

    # Drop enum types
    op.execute("DROP TYPE IF EXISTS log_level")
    op.execute("DROP TYPE IF EXISTS mistake_severity")
    op.execute("DROP TYPE IF EXISTS mistake_category")
    op.execute("DROP TYPE IF EXISTS pattern_type")
