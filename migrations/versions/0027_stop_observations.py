"""Where each holding's stop stood at every close

The paper book keeps each holding's current stop on its `positions` row and
overwrites it every session, so a stop raised tonight could not be told from one
raised a week ago -- and since the trailing stop began to run on 2026-12-05, the
stop moves every night a holding makes a new high. This table holds one row per
holding per decided session, written from the ladder's own output as it is
applied: the stop before and after, the rung it stands on, the close, the high
(or a short's low) since entry and the ATR it trailed by.

Written by `scripts/paper_live_shape.py`; read by `/paper/changes`. Additive: no
existing table changes, and a book written before it has no rows, which the
screen says rather than reporting no moves. Not a trading-logic change: the
ladder does not read this table.

Revision ID: 0027_stop_observations
Revises: 0026_position_lowest_since_entry
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_stop_observations"
down_revision: str | None = "0026_position_lowest_since_entry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stop_observations",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "portfolio_id",
            sa.BigInteger(),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        # Numeric(18, 6) matches `PRICE`.
        sa.Column("last_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("extreme", sa.Numeric(18, 6), nullable=True),
        sa.Column("atr", sa.Numeric(18, 6), nullable=True),
        sa.Column("r_multiple", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("initial_stop", sa.Numeric(18, 6), nullable=False),
        sa.Column("stop_before", sa.Numeric(18, 6), nullable=False),
        sa.Column("stop_after", sa.Numeric(18, 6), nullable=False),
        sa.Column("rung", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("sessions_held", sa.Integer(), nullable=False),
        sa.Column("exit_reason", sa.String(32), nullable=True),
        sa.UniqueConstraint(
            "portfolio_id", "session_date", "instrument_id", name="uq_stop_observation"
        ),
    )
    op.create_index(
        "ix_stop_observation_instrument",
        "stop_observations",
        ["portfolio_id", "instrument_id", "session_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_stop_observation_instrument", table_name="stop_observations")
    op.drop_table("stop_observations")
