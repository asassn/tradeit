"""A short in the record: written, read back, explained, and charged.

Added 2026-12-02 with ``docs/SHORT_SIDE_DESIGN.md`` §5. Pinned:

* a paper book made before ``positions.lowest_since_entry`` existed still
  reads -- the column is deferred, and the writer adds it to the file;
* a short's low round-trips through the record, and a short without one is
  left out rather than resumed from a guess, as a long without its high is;
* the journal says "sold short" and "bought to cover", and files a short sale
  as an entry and a cover as an exit;
* the snapshot's unrealised profit is on each position's own side;
* borrow is itemised, one row per short per close.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from tradeit.core.enums import PositionStatus, Side, TradingMode
from tradeit.execution.journal import JournalEntryKind
from tradeit.execution.live_shape import Acted, LadderState, SessionDecision
from tradeit.observability.portfolio_record import (
    load_ladder_state,
    record_borrow,
    record_decision,
    record_portfolio,
    record_portfolio_snapshot,
    sync_positions,
)
from tradeit.portfolio.base import PortfolioState, PositionState
from tradeit.storage.sqlite_record import add_missing_nullable_columns
from tradeit.storage.tables import Base, JournalEntry, Position

DAY = dt.date(2026, 12, 1)
AS_OF = dt.datetime.combine(DAY, dt.time(21), tzinfo=dt.UTC)


def _portfolio(db_session: Session) -> int:
    row = record_portfolio(
        db_session,
        name="swing",
        mode=TradingMode.PAPER,
        initial_capital=Decimal(100_000),
        inception_date=dt.date(2026, 1, 2),
    )
    return int(row.id)


def _held(portfolio_id: int, instrument_id: int, side: Side) -> PositionState:
    long = side is Side.LONG
    return PositionState(
        position_id=instrument_id,
        portfolio_id=portfolio_id,
        instrument_id=instrument_id,
        side=side,
        status=PositionStatus.OPEN,
        quantity=Decimal(100),
        average_entry_price=Decimal(100),
        stop_price=Decimal(92) if long else Decimal(108),
        opened_on=dt.date(2026, 11, 2),
        initial_stop_price=Decimal(92) if long else Decimal(108),
    )


def test_a_short_s_low_round_trips_and_a_long_never_writes_one(db_session: Session) -> None:
    pid = _portfolio(db_session)
    sync_positions(
        db_session,
        pid,
        [_held(pid, 1, Side.LONG), _held(pid, 2, Side.SHORT)],
        {
            1: LadderState(Decimal(110), 4, False),
            2: LadderState(Decimal(101), 4, False, lowest=Decimal(93)),
        },
        closed_on=DAY,
    )
    ladder = load_ladder_state(db_session, pid)
    assert ladder[1].lowest is None
    assert ladder[2].lowest == Decimal(93)
    rows = db_session.execute(select(Position.instrument_id, Position.lowest_since_entry)).all()
    lows = {int(instrument_id): low for instrument_id, low in rows}
    assert lows == {1: None, 2: Decimal(93)}


def test_a_short_without_its_low_is_left_out_not_resumed_from_a_guess(
    db_session: Session,
) -> None:
    pid = _portfolio(db_session)
    sync_positions(
        db_session,
        pid,
        [_held(pid, 2, Side.SHORT)],
        {2: LadderState(Decimal(101), 4, False, lowest=Decimal(93))},
        closed_on=DAY,
    )
    db_session.execute(sa.update(Position).values(lowest_since_entry=None))
    assert load_ladder_state(db_session, pid) == {}


def test_a_book_made_before_the_column_still_reads_and_is_upgraded(tmp_path: Path) -> None:
    """The paper book is a ``create_all`` file. Simulate one made before 0026:
    a long written, then the column taken away, as it never existed there."""
    engine = create_engine(f"sqlite:///{tmp_path / 'old.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    book = sessionmaker(bind=engine, future=True)()
    pid = _portfolio(book)
    sync_positions(
        book,
        pid,
        [_held(pid, 1, Side.LONG)],
        {1: LadderState(Decimal(110), 4, False)},
        closed_on=DAY,
    )
    book.commit()
    book.close()
    with engine.begin() as connection:
        connection.execute(sa.text("ALTER TABLE positions DROP COLUMN lowest_since_entry"))
    book = sessionmaker(bind=engine, future=True)()
    # Every reader on the dashboard selects whole Position rows; none may fail.
    assert len(book.execute(select(Position)).scalars().all()) == 1
    assert load_ladder_state(book, pid)[1].lowest is None
    book.close()

    assert add_missing_nullable_columns(engine, Base.metadata) == ["positions.lowest_since_entry"]
    assert add_missing_nullable_columns(engine, Base.metadata) == [], "idempotent"
    names = {c["name"] for c in sa.inspect(engine).get_columns("positions")}
    assert "lowest_since_entry" in names


def test_a_missing_column_that_is_not_nullable_is_refused(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'odd.sqlite'}", future=True)
    metadata = sa.MetaData()
    sa.Table("t", metadata, sa.Column("id", sa.Integer, primary_key=True))
    metadata.create_all(engine)
    later = sa.MetaData()
    sa.Table(
        "t",
        later,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("must", sa.Integer, nullable=False),
    )
    with pytest.raises(RuntimeError, match="nobody recorded"):
        add_missing_nullable_columns(engine, later)


def test_the_journal_names_a_short_sale_and_a_cover(db_session: Session) -> None:
    pid = _portfolio(db_session)
    record_decision(
        db_session,
        pid,
        SessionDecision(
            session_date=DAY,
            considered=2,
            entered=1,
            exits=1,
            declined=(),
            acted=(
                Acted(3, "sell_short", Decimal(40), "entry_signal", "40 shares"),
                Acted(4, "buy_to_cover", Decimal(25), "stop_loss", "price above stop"),
                Acted(5, "buy", Decimal(10), "entry_signal", "10 shares"),
            ),
        ),
    )
    rows = {
        int(r.instrument_id): (r.entry_type, r.summary)
        for r in db_session.execute(select(JournalEntry)).scalars()
        if r.instrument_id is not None
    }
    assert rows[3] == ("entry", "sold short 40 shares: entry_signal")
    assert rows[4] == ("exit", "bought to cover 25 shares: stop_loss")
    assert rows[5] == ("entry", "bought 10 shares: entry_signal"), "a long reads as before"


def test_unrealised_profit_is_on_each_position_s_own_side(db_session: Session) -> None:
    pid = _portfolio(db_session)
    state = PortfolioState(
        portfolio_id=pid,
        as_of=AS_OF,
        cash=Decimal(100_000),
        equity=Decimal(100_000),
        positions=(_held(pid, 1, Side.LONG), _held(pid, 2, Side.SHORT)),
        last_prices={1: Decimal(110), 2: Decimal(90)},
    )
    row = record_portfolio_snapshot(db_session, state, session_date=DAY)
    assert row.long_market_value == Decimal(11_000)
    assert row.short_market_value == Decimal(9_000), "what the short would cost to buy back"
    assert row.unrealised_pnl == Decimal(1_000) + Decimal(1_000)


def test_borrow_is_itemised_one_row_per_short(db_session: Session) -> None:
    pid = _portfolio(db_session)
    count = record_borrow(
        db_session,
        pid,
        DAY,
        {2: Decimal("1.2"), 9: Decimal("0.4")},
        annual_rate=Decimal("0.03"),
    )
    rows = (
        db_session.execute(
            select(JournalEntry).where(JournalEntry.entry_type == str(JournalEntryKind.BORROW))
        )
        .scalars()
        .all()
    )
    assert count == 2 and sorted(int(r.instrument_id) for r in rows) == [2, 9]
