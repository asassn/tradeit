"""The paper run writes each fill against the order that produced it.

Found 2026-11-28: the book kept orders, positions and equity but no fill, so
every closed position read ``realised_pnl`` 0 and nothing on disk could say
what a trade made. These hold the three properties the writer needs: the fill
lands on its own order at the venue's price, a replayed session writes nothing
twice, and a fill with no order behind it is refused.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.unit.test_paper_orders_in_flight import _close, _entry, _restart
from tests.unit.test_paper_session_resume import DAYS, _bar, _driver, _portfolio, _venue
from tradeit.observability.portfolio_record import sync_executions
from tradeit.storage.tables import Execution, Order

#: `_venue()` opens its account as "t".
ACCOUNT = "t"


def test_a_fill_is_written_against_its_order_at_the_venues_price(db_session: Session) -> None:
    pid = _portfolio(db_session)
    broker = _venue()
    driver = _driver(db_session, broker, portfolio_id=pid)
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_entry(DAYS[0])])  # type: ignore[list-item]
    _close(db_session, pid, driver, broker, DAYS[0])
    outcome = driver.run_session(DAYS[1], {1: _bar(DAYS[1], 101)}, [])
    _close(db_session, pid, driver, broker, DAYS[1])
    (fill,) = outcome.fills

    assert (
        sync_executions(db_session, pid, outcome.fills, account_id=ACCOUNT, session_date=DAYS[1])
        == 1
    )

    (row,) = db_session.execute(select(Execution)).scalars()
    (order,) = db_session.execute(select(Order).where(Order.portfolio_id == pid)).scalars()
    assert row.order_id == order.id
    assert row.price == fill.price
    assert row.quantity == fill.quantity
    assert row.commission == fill.commission
    assert row.session_date == DAYS[1]


def test_a_replayed_session_writes_no_fill_twice(db_session: Session) -> None:
    pid = _portfolio(db_session)
    broker = _venue()
    driver = _driver(db_session, broker, portfolio_id=pid)
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_entry(DAYS[0])])  # type: ignore[list-item]
    _close(db_session, pid, driver, broker, DAYS[0])
    outcome = driver.run_session(DAYS[1], {1: _bar(DAYS[1], 101)}, [])
    _close(db_session, pid, driver, broker, DAYS[1])

    for _ in range(2):
        sync_executions(db_session, pid, outcome.fills, account_id=ACCOUNT, session_date=DAYS[1])
    assert len(db_session.execute(select(Execution)).scalars().all()) == 1


def test_an_order_filled_after_a_restart_is_found_by_its_broker_id(db_session: Session) -> None:
    """The order was written by the first process; the fill arrives in the
    second. The venue's sequence survives the restart, so the id still meets."""
    bars = {day: _bar(day, 100 + i) for i, day in enumerate(DAYS[:2])}
    pid = _portfolio(db_session)
    broker = _venue()
    first = _driver(db_session, broker, portfolio_id=pid)
    first.run_session(DAYS[0], {1: bars[DAYS[0]]}, [_entry(DAYS[0])])  # type: ignore[list-item]
    _close(db_session, pid, first, broker, DAYS[0])

    second, _ = _restart(db_session, pid, bars)
    outcome = second.run_session(DAYS[1], {1: bars[DAYS[1]]}, [])
    assert (
        sync_executions(db_session, pid, outcome.fills, account_id=ACCOUNT, session_date=DAYS[1])
        == 1
    )


def test_a_fill_with_no_recorded_order_is_refused(db_session: Session) -> None:
    pid = _portfolio(db_session)
    broker = _venue()
    driver = _driver(db_session, broker, portfolio_id=pid)
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_entry(DAYS[0])])  # type: ignore[list-item]
    # The orders are never written, so the fill has nothing to stand on.
    outcome = driver.run_session(DAYS[1], {1: _bar(DAYS[1], 101)}, [])
    with pytest.raises(ValueError, match="no recorded order"):
        sync_executions(
            db_session,
            pid,
            outcome.fills,
            account_id=ACCOUNT,
            session_date=dt.date(2026, 1, 2),
        )
