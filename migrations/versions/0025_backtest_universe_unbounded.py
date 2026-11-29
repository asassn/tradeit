"""A backtest run keeps its whole universe, not its first 64 characters

Found 2026-11-29 (`docs/prereg/RERUN_SPLIT_FIX_2026-11-29.md`): every decision
and robustness record ran on a 195-name universe and stored
`A,AAL,AAON,AAPL,AB,ABAX,ABCB,ABM,ABT,ACCS,ACER,ACFN,ACH,ACHV,ACI` -- exactly
64 characters, cut off by `spec.universe[:64]` with no mark. The full list
existed only in a scratch file, since deleted, and a re-run read the stored
prefix as the universe and reproduced nothing. It was recovered from a session
transcript; the next one might not be.

`backtest_runs.universe` becomes TEXT and the recorder stores it whole. The
alternative of a digest plus a count was rejected: a digest says the universe
differs without saying how, and the point of the column is that a reader can
re-run the record from it.

## No backfill

Rows already written keep their 64-character prefix: the rest was never
stored. Downgrade refuses while any row is longer, because narrowing would
truncate silently -- the defect this migration removes.

Revision ID: 0025_backtest_universe_unbounded
Revises: 0024_rule_observations
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_backtest_universe_unbounded"
down_revision: str | None = "0024_rule_observations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_WIDTH = 64


def _is_sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def upgrade() -> None:
    if _is_sqlite():
        # SQLite stores VARCHAR(n) as TEXT and ignores n; the cut was made by
        # the recorder, not the engine.
        return
    op.alter_column(
        "backtest_runs",
        "universe",
        existing_type=sa.String(length=OLD_WIDTH),
        type_=sa.Text(),
        existing_nullable=False,
    )


def downgrade() -> None:
    if _is_sqlite():
        return
    too_long = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM backtest_runs WHERE length(universe) > :n"),
            {"n": OLD_WIDTH},
        )
        .scalar_one()
    )
    if too_long:
        raise RuntimeError(
            f"{too_long} backtest run(s) record a universe longer than {OLD_WIDTH} "
            "characters; narrowing would cut each to a prefix that cannot be re-run."
        )
    op.alter_column(
        "backtest_runs",
        "universe",
        existing_type=sa.Text(),
        type_=sa.String(length=OLD_WIDTH),
        existing_nullable=False,
    )
