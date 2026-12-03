"""A short position's low since entry, which its trailing stop follows

The paper book can hold a short since 2026-12-02 (`docs/SHORT_SIDE_DESIGN.md`
§5). A long's trail follows the high since entry, recorded in
`highest_since_entry` (migration 0022) so a restart does not reset it; a
short's follows the low, and needs the same.

Nullable and not backfilled: every row written before this is a long, for which
the column means nothing, and a long keeps it null.

Revision ID: 0026_position_lowest_since_entry
Revises: 0025_backtest_universe_unbounded
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_position_lowest_since_entry"
down_revision: str | None = "0025_backtest_universe_unbounded"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("positions", sa.Column("lowest_since_entry", sa.Numeric(18, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("positions", "lowest_since_entry")
