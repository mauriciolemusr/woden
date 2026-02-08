"""Add missing position columns

Revision ID: 002
Revises: 001
Create Date: 2026-02-01

Adds columns that were added to the PositionModel but missing from the database:
- proposal_id, side, entry_quantity, average_cost
- unrealized_pnl_percent, realized_pnl, strategy_name, closed_at
- created_at, updated_at
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add proposal_id column with foreign key
    op.add_column(
        "positions",
        sa.Column(
            "proposal_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_positions_proposal_id",
        "positions",
        "trade_proposals",
        ["proposal_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_positions_proposal_id", "positions", ["proposal_id"])

    # Add side column
    op.add_column(
        "positions",
        sa.Column("side", sa.String(20), nullable=True),
    )
    # Set default value for existing rows, then make non-nullable
    op.execute("UPDATE positions SET side = 'long' WHERE side IS NULL")
    op.alter_column("positions", "side", nullable=False)

    # Add entry_quantity column
    op.add_column(
        "positions",
        sa.Column("entry_quantity", sa.Integer(), nullable=True),
    )
    # Set entry_quantity = quantity for existing rows
    op.execute("UPDATE positions SET entry_quantity = quantity WHERE entry_quantity IS NULL")
    op.alter_column("positions", "entry_quantity", nullable=False)

    # Add average_cost column
    op.add_column(
        "positions",
        sa.Column(
            "average_cost",
            sa.Numeric(precision=12, scale=4),
            nullable=True,
        ),
    )
    # Set average_cost = entry_price for existing rows
    op.execute("UPDATE positions SET average_cost = entry_price WHERE average_cost IS NULL")
    op.alter_column("positions", "average_cost", nullable=False)

    # Add unrealized_pnl_percent column
    op.add_column(
        "positions",
        sa.Column(
            "unrealized_pnl_percent",
            sa.Numeric(precision=10, scale=4),
            nullable=False,
            server_default="0",
        ),
    )

    # Add realized_pnl column
    op.add_column(
        "positions",
        sa.Column(
            "realized_pnl",
            sa.Numeric(precision=14, scale=4),
            nullable=False,
            server_default="0",
        ),
    )

    # Add strategy_name column
    op.add_column(
        "positions",
        sa.Column("strategy_name", sa.String(100), nullable=True),
    )

    # Add closed_at column
    op.add_column(
        "positions",
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Add created_at and updated_at columns
    op.add_column(
        "positions",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.add_column(
        "positions",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    # Update unrealized_pnl precision to match model (14, 4 instead of 12, 4)
    op.alter_column(
        "positions",
        "unrealized_pnl",
        type_=sa.Numeric(precision=14, scale=4),
        existing_type=sa.Numeric(precision=12, scale=4),
    )


def downgrade() -> None:
    # Revert unrealized_pnl precision
    op.alter_column(
        "positions",
        "unrealized_pnl",
        type_=sa.Numeric(precision=12, scale=4),
        existing_type=sa.Numeric(precision=14, scale=4),
    )

    # Drop columns in reverse order
    op.drop_column("positions", "updated_at")
    op.drop_column("positions", "created_at")
    op.drop_column("positions", "closed_at")
    op.drop_column("positions", "strategy_name")
    op.drop_column("positions", "realized_pnl")
    op.drop_column("positions", "unrealized_pnl_percent")
    op.drop_column("positions", "average_cost")
    op.drop_column("positions", "entry_quantity")
    op.drop_column("positions", "side")
    op.drop_index("ix_positions_proposal_id", table_name="positions")
    op.drop_constraint("fk_positions_proposal_id", "positions", type_="foreignkey")
    op.drop_column("positions", "proposal_id")
