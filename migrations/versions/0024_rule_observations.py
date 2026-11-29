"""What the entry rule held for every security it watches, per close

The Opportunities screen shows what each horizon would consider today. The
paper book's journal records the candidates its rule raised and what it did
with each; it records nothing about the rest of the universe, so a screen
built on it could not show a security that had not signalled or say how far
it was from signalling. This table holds one row per security per decided
session: the rule's own moving averages (after split restatement), whether it
crossed, whether the security printed that close, its 60-session volatility,
and -- when the splice refused it -- why it was not shown to the rule at all.

Written by `scripts/paper_live_shape.py`; read by `/paper/opportunities`.
Additive: no existing table changes, and a book written before it simply has
no observations, which the screen says rather than showing an empty market.
Not a trading-logic change: the rule does not read this table.

Revision ID: 0024_rule_observations
Revises: 0023_order_intended_stop
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_rule_observations"
down_revision: str | None = "0023_order_intended_stop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rule_observations",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "portfolio_id",
            sa.BigInteger(),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("sessions_held", sa.Integer(), nullable=False),
        # Numeric(18, 6) matches `PRICE`.
        sa.Column("close", sa.Numeric(18, 6), nullable=True),
        sa.Column("fast_mean", sa.Numeric(18, 6), nullable=True),
        sa.Column("slow_mean", sa.Numeric(18, 6), nullable=True),
        sa.Column("above", sa.Boolean(), nullable=True),
        sa.Column("crossed_up", sa.Boolean(), nullable=False),
        sa.Column("printed", sa.Boolean(), nullable=False),
        sa.Column("volatility_60", sa.Float(), nullable=True),
        sa.Column("excluded", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "portfolio_id", "session_date", "instrument_id", name="uq_rule_observation"
        ),
    )
    op.create_index(
        "ix_rule_observation_session", "rule_observations", ["portfolio_id", "session_date"]
    )


def downgrade() -> None:
    op.drop_index("ix_rule_observation_session", table_name="rule_observations")
    op.drop_table("rule_observations")
