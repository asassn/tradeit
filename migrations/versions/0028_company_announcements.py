"""What the watched companies tell the SEC, and every night we asked

Two tables for the forward record, written by the nightly job through
`tradeit.forward.announcements`: one row per 8-K or 6-K, with the instant it
became public and how that instant is known, and one row per company per night
saying whether the SEC answered -- so "no announcement" can be told from "nobody
looked".

Additive. The forward record itself is a SQLite file built with `create_all`;
this creates the tables in the platform schema, where they are empty, as
`0021_forward_observations` did. Nothing that trades reads either.

Revision ID: 0028_company_announcements
Revises: 0027_stop_observations
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tradeit.storage.tables import UTCDateTime

revision: str = "0028_company_announcements"
down_revision: str | None = "0027_stop_observations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "company_announcements",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("sec_cik", sa.BigInteger(), nullable=False),
        sa.Column("accession", sa.String(32), nullable=False),
        sa.Column("form_type", sa.String(32), nullable=False),
        sa.Column("items", sa.String(128), nullable=True),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("accepted_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column("public_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column("public_at_source", sa.String(16), nullable=False),
        sa.Column("reported_on", sa.Date(), nullable=True),
        sa.Column("document", sa.String(255), nullable=True),
        sa.Column("first_seen_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column(
            "ingested_at", UTCDateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("source", sa.String(64), nullable=False),
        sa.UniqueConstraint("instrument_id", "accession", name="uq_company_announcement"),
    )
    op.create_index(
        "ix_company_announcement_public", "company_announcements", ["instrument_id", "public_at"]
    )
    op.create_table(
        "announcement_checks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("sec_cik", sa.BigInteger(), nullable=True),
        sa.Column("asked_at", UTCDateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("new_announcements", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latest_filing_on", sa.Date(), nullable=True),
        sa.Column("covers_from", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.UniqueConstraint("symbol", "asked_at", name="uq_announcement_check"),
    )
    op.create_index(
        "ix_announcement_check_instrument", "announcement_checks", ["instrument_id", "asked_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_announcement_check_instrument", table_name="announcement_checks")
    op.drop_table("announcement_checks")
    op.drop_index("ix_company_announcement_public", table_name="company_announcements")
    op.drop_table("company_announcements")
