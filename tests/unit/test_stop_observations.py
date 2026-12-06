"""Each holding's stop is recorded every close, from the ladder's own output.

Until 2026-12-06 the paper book kept a holding's *current* stop and overwrote it
every session, so "Since the last close" could not say a stop had moved at
that close and said so instead. With the trailing stop running since
2026-12-05 a stop moves on every new high, which made the gap a daily one.

These tests hold four things:

* a reading is written for **every** holding at **every** decided close, moved
  or not, and it is the ladder's own answer -- the same stop and the same
  inputs the ladder was handed, not a recomputation;
* its rung is where the stop **sits**, read by the same function that labels an
  exit, not the stage the ladder proposed that session;
* the recorder writes them in the decision's transaction;
* the changes payload lists the stops that moved, and names the gap only for a
  close before the book began recording them.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from itertools import pairwise
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.unit.test_trailing_stop_wiring import (
    _candidate,
    _cycle,
    _SpyLadder,
    _winner_that_turns,
)
from tradeit.api.changes_route import STOPS_NOT_RECORDED, session_changes
from tradeit.config import Settings, TradingMode
from tradeit.core.enums import ExitReason, PositionStatus, Side
from tradeit.core.models import OhlcvBar
from tradeit.execution.live_shape import LiveShapedSession, StopReading
from tradeit.execution.paper import PaperBroker
from tradeit.execution.service import BrokerExecutionService
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.observability.portfolio_record import (
    record_decision,
    record_portfolio,
    record_portfolio_snapshot,
)
from tradeit.portfolio.base import PositionState
from tradeit.portfolio.stops import StopContext, StopLadder, StopStage, stop_rung
from tradeit.storage.tables import Portfolio, StopObservation
from tradeit.strategy.config import StrategyConfig


def _drive(
    db_session: Session, bars: dict[dt.date, dict[int, OhlcvBar]], *, record: bool = False
) -> tuple[_SpyLadder, dict[dt.date, tuple[StopReading, ...]], Portfolio | None]:
    """The paper book over ``bars``, entering at session 20, optionally recorded."""
    config = StrategyConfig(name="ma_cross_baseline")
    ladder = _SpyLadder(config=config.exits)
    broker = PaperBroker(
        account_id="t",
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=Decimal("0.02")),
        starting_cash=Decimal(100_000),
        settings=Settings(trading_mode=TradingMode.PAPER),
    )
    driver = LiveShapedSession(
        cycle=_cycle(ladder, config),
        service=BrokerExecutionService(
            broker=broker,
            session=db_session,
            price_tolerance=Decimal("0.01"),
            cash_tolerance=Decimal("1.00"),
        ),
        broker=broker,
        initial_capital=Decimal(100_000),
    )
    days = sorted(bars)
    row = (
        record_portfolio(
            db_session,
            name="swing-paper",
            mode=TradingMode.PAPER,
            initial_capital=Decimal(100_000),
            inception_date=days[0],
        )
        if record
        else None
    )
    readings: dict[dt.date, tuple[StopReading, ...]] = {}
    for k, day in enumerate(days):
        driver.run_session(day, bars[day], [_candidate(day)] if k == 20 else [])
        decision = driver.last_decision()
        assert decision is not None
        readings[day] = decision.stops
        if row is not None:
            record_decision(db_session, int(row.id), decision)
            record_portfolio_snapshot(db_session, driver.state(int(row.id)), session_date=day)
            db_session.flush()
    return ladder, readings, row


def test_every_held_close_has_one_reading_and_it_is_the_ladders_own(db_session: Session) -> None:
    ladder, readings, _ = _drive(db_session, _winner_that_turns())
    held = [r for day in sorted(readings) for r in readings[day]]
    # One reading per time the ladder was asked, in the same order: none
    # skipped on a quiet close, none invented on a flat one.
    assert len(held) == len(ladder.advanced) > 0
    assert all(len(rs) <= 1 for rs in readings.values())
    for reading, (context, update) in zip(held, ladder.advanced, strict=True):
        assert reading.last_price == context.last_price
        assert reading.extreme == context.high_since_entry
        assert reading.atr == context.atr
        assert reading.sessions_held == context.sessions_held
        assert reading.stop_before == update.previous_stop
        assert reading.stop_after == update.stop_price
        assert reading.note == update.reason


def test_the_readings_climb_the_rungs_and_name_the_exit(db_session: Session) -> None:
    _, readings, _ = _drive(db_session, _winner_that_turns())
    held = [r for day in sorted(readings) for r in readings[day]]
    rungs = [r.rung for r in held]
    first = {rung: rungs.index(rung) for rung in (StopStage.BREAKEVEN, StopStage.TRAILING)}
    assert rungs[0] == StopStage.INITIAL
    assert 0 < first[StopStage.BREAKEVEN] < first[StopStage.TRAILING]
    # Each reading's "after" is the next reading's "before": no move is lost
    # between two closes, and none goes backwards.
    for earlier, later in pairwise(held):
        assert later.stop_before == earlier.stop_after
        assert later.stop_after >= later.stop_before
    # Each close the ladder signalled an exit names it: a third off at 2R on
    # the way up, then the rest on the trail.
    exits = [r for r in held if r.exit_reason is not None]
    assert [r.exit_reason for r in exits] == [
        str(ExitReason.PARTIAL_PROFIT),
        str(ExitReason.TRAILING_STOP),
    ]
    assert exits[-1].rung == StopStage.TRAILING
    assert all(r.moved == (r.stop_after != r.stop_before) for r in held)
    assert sum(r.moved for r in held) > 2


def test_the_rung_is_where_the_stop_sits_not_the_stage_proposed() -> None:
    """A trailed stop on a trade that slipped back under the trail trigger.

    The ladder proposes breakeven (1.25R is past 1R and short of 1.5R) and the
    ratchet keeps the trailed 105 in force. The stop is on the trailing rung,
    and an exit there is a trailing exit; reading the proposed stage instead
    would call it breakeven.
    """
    ladder = StopLadder(config=StrategyConfig(name="ma_cross_baseline").exits)
    position = PositionState(
        position_id=1,
        portfolio_id=1,
        instrument_id=1,
        side=Side.LONG,
        status=PositionStatus.OPEN,
        quantity=Decimal(10),
        average_entry_price=Decimal(100),
        stop_price=Decimal(105),
        initial_stop_price=Decimal(92),
        target_price=None,
        opened_on=dt.date(2015, 1, 1),
    )
    context = StopContext(
        last_price=Decimal(110),
        high_since_entry=Decimal(125),
        sessions_held=10,
        partial_profit_taken=False,
        atr=Decimal(2),
    )
    update = ladder.advance(position, context)
    assert update.stage == StopStage.BREAKEVEN
    assert update.stop_price == Decimal(105)
    assert stop_rung(Side.LONG, Decimal(100), Decimal(92), update.stop_price) == StopStage.TRAILING


def test_the_rung_reads_the_same_for_a_short_mirrored() -> None:
    entry, initial = Decimal(100), Decimal(108)
    assert stop_rung(Side.SHORT, entry, initial, Decimal(108)) == StopStage.INITIAL
    assert stop_rung(Side.SHORT, entry, initial, Decimal(100)) == StopStage.BREAKEVEN
    assert stop_rung(Side.SHORT, entry, initial, Decimal(96)) == StopStage.TRAILING
    assert stop_rung(Side.LONG, entry, Decimal(92), Decimal(92)) == StopStage.INITIAL
    assert stop_rung(Side.LONG, entry, Decimal(92), Decimal(100)) == StopStage.BREAKEVEN


def _changes(db_session: Session, row: Portfolio, day: dt.date) -> dict[str, Any]:
    return session_changes(db_session, row, session=day)


def _stops(answer: dict[str, Any]) -> list[dict[str, Any]]:
    return next(g["items"] for g in answer["groups"] if g["key"] == "stops")


def test_the_recorder_writes_every_reading_and_the_changes_list_the_moves(
    db_session: Session,
) -> None:
    _, readings, row = _drive(db_session, _winner_that_turns(), record=True)
    assert row is not None
    rows = db_session.execute(select(StopObservation)).scalars().all()
    assert len(rows) == sum(len(r) for r in readings.values())
    # Round-tripped to the stored precision without loss: the stop the book
    # trades on and the stop the record states are the same number.
    by_day = {r.session_date: r for r in rows}
    for day, rs in readings.items():
        for reading in rs:
            stored = by_day[day]
            assert Decimal(str(stored.stop_after)) == reading.stop_after
            assert stored.rung == reading.rung

    moved = {day for day, rs in readings.items() if any(r.moved for r in rs)}
    held_still = {day for day, rs in readings.items() if rs and not any(r.moved for r in rs)}
    days = sorted(readings)
    trailed = next(d for d in days if d in moved and readings[d][0].rung == StopStage.TRAILING)
    (item,) = _stops(_changes(db_session, row, trailed))
    reading = readings[trailed][0]
    assert item["text"].startswith(
        f"#1: stop raised from ${reading.stop_before:,.2f} to ${reading.stop_after:,.2f}"
    )
    assert "below its high of" in item["text"] and "average daily range" in item["text"]
    assert item["source"].startswith("stop observation ")

    to_entry = next(d for d in days if d in moved and readings[d][0].rung == StopStage.BREAKEVEN)
    (item,) = _stops(_changes(db_session, row, to_entry))
    # The fill price, not the 100 the entry was decided at: breakeven is what
    # the shares cost.
    entry = readings[to_entry][0].entry_price
    assert f"to ${entry:,.2f}, the price it was bought at" in item["text"]

    # A stop that held still is recorded, and therefore not a gap and not a change.
    still = next(d for d in days[1:] if d in held_still)
    answer = _changes(db_session, row, still)
    assert _stops(answer) == []
    assert STOPS_NOT_RECORDED not in answer["unknown"]


def test_a_close_before_the_book_recorded_stops_says_so(db_session: Session) -> None:
    """The book's first close with stop rows is when the record starts.

    Closes before it held positions whose stops may have moved, and the payload
    says it cannot tell, rather than reporting none moved.
    """
    _, readings, row = _drive(db_session, _winner_that_turns(), record=True)
    assert row is not None
    days = sorted(d for d, rs in readings.items() if rs)
    cut = days[5]
    for stale in db_session.execute(
        select(StopObservation).where(StopObservation.session_date < cut)
    ).scalars():
        db_session.delete(stale)
    db_session.flush()
    before = _changes(db_session, row, days[3])
    assert STOPS_NOT_RECORDED in before["unknown"]
    assert _stops(before) == []
    assert STOPS_NOT_RECORDED not in _changes(db_session, row, cut)["unknown"]
