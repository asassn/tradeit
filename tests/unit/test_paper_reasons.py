"""Why the paper book sent each order, recorded with the order.

Until 2026-11-29 every sell's intent read "x from live-shaped session", so a
book that sold could not say whether a stop was hit or a time stop ran out,
though the stop ladder had named the reason a moment before. The Ask screen
answers "why did it sell?" from these rows. Through the real driver and the
real ladder: a buy at 100 with its 8% stop, then a close at 80.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.unit.test_paper_session_resume import (
    DAYS,
    _bar,
    _candidate,
    _driver,
    _portfolio,
    _venue,
)
from tradeit.core.enums import ExitReason
from tradeit.execution.journal import JournalEntryKind
from tradeit.observability.portfolio_record import record_decision
from tradeit.storage.tables import JournalEntry


def _bought_then_fell(db_session: Session):  # type: ignore[no-untyped-def]
    driver = _driver(db_session, _venue())
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])
    bought = driver.last_decision()
    driver.run_session(DAYS[1], {1: _bar(DAYS[1], 100)}, [])
    driver.run_session(DAYS[2], {1: _bar(DAYS[2], 80)}, [])
    return driver, bought, driver.last_decision()


def test_a_buy_carries_the_reason_and_what_bound_its_size(db_session: Session) -> None:
    _, bought, _ = _bought_then_fell(db_session)

    (act,) = bought.acted
    assert (act.side, act.reason) == ("buy", "entry_signal")
    assert act.binding_constraint
    assert act.binding_constraint in act.detail
    assert act.stop_price is not None and act.entry_price is not None


def test_a_sell_carries_the_stop_that_closed_it(db_session: Session) -> None:
    _, _, sold = _bought_then_fell(db_session)

    (act,) = sold.acted
    assert act.side == "sell"
    assert act.reason == str(ExitReason.STOP_LOSS)
    assert "stop" in act.detail


def test_each_order_is_journalled_with_its_reason(db_session: Session) -> None:
    pid = _portfolio(db_session)
    _, bought, sold = _bought_then_fell(db_session)
    record_decision(db_session, pid, bought)
    written = record_decision(db_session, pid, sold)
    db_session.flush()

    assert written.acted == 1
    rows = db_session.execute(select(JournalEntry).order_by(JournalEntry.id)).scalars().all()
    entry = next(r for r in rows if r.entry_type == str(JournalEntryKind.ENTRY))
    exit_ = next(r for r in rows if r.entry_type == str(JournalEntryKind.EXIT))
    assert entry.context["reason"] == "entry_signal"
    assert exit_.context["reason"] == str(ExitReason.STOP_LOSS)
    assert exit_.rationale and "stop" in exit_.rationale


def test_the_order_itself_names_the_reason(db_session: Session) -> None:
    driver, _, _ = _bought_then_fell(db_session)

    intents = [request.intent for request, _ in driver.broker.order_history()]  # type: ignore[attr-defined]
    assert intents[0].startswith("entry:")
    assert intents[-1] == f"exit: {ExitReason.STOP_LOSS}"
