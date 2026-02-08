"""Add trade logging fields to trade_entries and trade_proposals

Revision ID: 008
Revises: 007
Create Date: 2026-02-08

Adds columns for task 4.6 (trade execution logging):
- trade_entries: confirmation_source, confirmed_at, proposal_context, slippage_cents
- trade_proposals: confirmation_source, confirmed_at
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # === trade_entries: new logging columns ===

    # Where was the trade confirmed from?
    op.add_column(
        "trade_entries",
        sa.Column(
            "confirmation_source",
            sa.String(20),
            nullable=True,
            comment="ui | whatsapp",
        ),
    )

    # When was the trade confirmed by the user?
    op.add_column(
        "trade_entries",
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # Full original proposal snapshot (reasoning, confidence, market state)
    op.add_column(
        "trade_entries",
        sa.Column(
            "proposal_context",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment="Full proposal snapshot at confirmation time",
        ),
    )

    # Difference between proposed price and actual fill price, in cents
    op.add_column(
        "trade_entries",
        sa.Column(
            "slippage_cents",
            sa.Numeric(precision=10, scale=2),
            nullable=True,
            comment="(fill_price - proposed_price) * 100",
        ),
    )

    # === trade_proposals: confirmation tracking ===

    op.add_column(
        "trade_proposals",
        sa.Column(
            "confirmation_source",
            sa.String(20),
            nullable=True,
            comment="ui | whatsapp",
        ),
    )

    op.add_column(
        "trade_proposals",
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("trade_proposals", "confirmed_at")
    op.drop_column("trade_proposals", "confirmation_source")
    op.drop_column("trade_entries", "slippage_cents")
    op.drop_column("trade_entries", "proposal_context")
    op.drop_column("trade_entries", "confirmed_at")
    op.drop_column("trade_entries", "confirmation_source")
