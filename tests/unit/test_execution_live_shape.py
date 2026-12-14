"""The loop a backtest structurally cannot have.

In a backtest the book and the venue are the same object, so our view of what
we hold is true by construction. In live the broker owns the book and we own a
model that can be wrong, and *that* is the failure mode paper trading exists to
rehearse.

The property under test throughout: **our state is an independent model updated
only from reported fills, and a drift between it and the broker is caught.** A
session driver that read the book back from the broker would reconcile the
broker against itself and agree forever -- which is the failure
`BrokerExecutionService` refuses to perform, and the easiest mistake to make
here.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from tradeit.config import Settings, TradingMode
from tradeit.core.enums import (
    Bartimeframe,
    ExitReason,
    KnowledgeTimeSource,
    OrderSide,
    PositionStatus,
    Side,
    SignalDirection,
)
from tradeit.core.models import OhlcvBar
from tradeit.execution.base import Fill
from tradeit.execution.live_shape import LadderState, LiveShapedSession, Lot
from tradeit.execution.paper import PaperBroker
from tradeit.execution.service import BrokerExecutionService
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.base import PortfolioState, PositionState
from tradeit.portfolio.cycle import EntryCandidate, PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopLadder
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import GrossExposureRule, MaxPositionsRule, PortfolioHeatRule
from tradeit.strategy.base import OpportunityScore, ScoreComponent
from tradeit.strategy.config import StrategyConfig

DAY1 = dt.date(2015, 6, 1)
DAY2 = dt.date(2015, 6, 2)
DAY3 = dt.date(2015, 6, 3)


def _bar(
    instrument_id: int = 1,
    session_date: dt.date = DAY1,
    open_: int | str = 100,
    close: int | str = 101,
    volume: int = 5_000_000,
) -> OhlcvBar:
    body = (Decimal(open_), Decimal(close))
    stamp = dt.datetime.combine(session_date, dt.time(20), tzinfo=dt.UTC)
    return OhlcvBar(
        instrument_id=instrument_id,
        timeframe=Bartimeframe.D1,
        session_date=session_date,
        open=Decimal(open_),
        high=max(body) + 1,
        low=min(body) - 1,
        close=Decimal(close),
        volume=Decimal(volume),
        event_time=stamp,
        knowledge_time=stamp,
        knowledge_source=KnowledgeTimeSource.SYNTHETIC,
    )


def _candidate(instrument_id: int = 1, entry: str = "101", stop: str = "93") -> EntryCandidate:
    return EntryCandidate(
        score=OpportunityScore(
            instrument_id=instrument_id,
            session_date=DAY1,
            direction=SignalDirection.LONG,
            total=0.5,
            components=(ScoreComponent(name="s", raw_value=0.5, normalised=0.5, weight=1.0),),
            feature_set_digest="t",
            strategy_config_digest="t",
        ),
        entry_price=Decimal(entry),
        stop_price=Decimal(stop),
        sector="Manufacturing",
    )


def _driver(db_session: Session, cash: int = 100_000) -> LiveShapedSession:
    config = StrategyConfig(name="ma_cross_baseline")
    broker = PaperBroker(
        account_id="t",
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=Decimal("0.02")),
        starting_cash=Decimal(cash),
        settings=Settings(trading_mode=TradingMode.PAPER),
    )
    service = BrokerExecutionService(
        broker=broker,
        session=db_session,
        price_tolerance=Decimal("0.01"),
        cash_tolerance=Decimal("1.00"),
    )
    return LiveShapedSession(
        cycle=PortfolioCycle(
            sizer=RiskBasedSizer(
                sizing=config.sizing, risk=config.risk, max_participation=Decimal("0.02")
            ),
            engine=MostRestrictiveEngine(
                rule_set=(
                    PortfolioHeatRule(config=config.risk),
                    MaxPositionsRule(config=config.risk),
                    GrossExposureRule(config=config.risk),
                ),
                sizing=config.sizing,
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=config.exits),
        ),
        service=service,
        broker=broker,
        initial_capital=Decimal(cash),
    )


def test_a_quiet_session_still_produces_an_outcome(db_session: Session) -> None:
    driver = _driver(db_session)
    outcome = driver.run_session(DAY1, {1: _bar()}, [])
    assert outcome.fills == ()
    assert outcome.orders_placed == 0
    assert outcome.discrepancies == 0
    assert outcome.equity == Decimal(100_000)


def test_an_order_is_placed_then_filled_on_the_next_session(db_session: Session) -> None:
    """The temporal shape: decide on one session, fill on the next."""
    driver = _driver(db_session)
    first = driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    assert first.orders_placed == 1
    assert first.fills == ()

    second = driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    assert len(second.fills) == 1
    assert second.positions == 1
    assert second.discrepancies == 0


def test_our_model_and_the_broker_agree_after_a_fill(db_session: Session) -> None:
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])

    ours = driver.state()
    theirs = driver.broker.list_positions()  # type: ignore[attr-defined]
    assert len(theirs) == 1
    assert ours.open_positions[0].quantity == theirs[0].quantity
    assert driver.equity == pytest.approx(driver.broker.equity)  # type: ignore[attr-defined]


def test_a_drift_in_our_model_is_caught_and_halts(db_session: Session) -> None:
    """The whole point. If this passes trivially, the driver is reading the
    book back from the broker and reconciling it against itself."""
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    assert not driver.service.is_halted(driver.portfolio_id)

    # Corrupt OUR view only, as a missed partial fill would.
    driver._lots[1].quantity += Decimal(7)

    outcome = driver.run_session(DAY3, {1: _bar(session_date=DAY3)}, [])

    assert outcome.discrepancies >= 1
    assert outcome.halted
    assert outcome.orders_placed == 0, "decided while holding a book known to be wrong"


def test_a_position_the_broker_does_not_have_is_caught(db_session: Session) -> None:
    driver = _driver(db_session)
    driver._lots[9] = Lot(
        instrument_id=9,
        quantity=Decimal(10),
        entry_price=Decimal(50),
        initial_stop=Decimal(46),
        current_stop=Decimal(46),
        highest=Decimal(50),
        opened_on=DAY1,
    )
    outcome = driver.run_session(DAY1, {9: _bar(instrument_id=9)}, [])
    assert outcome.halted


def test_an_entry_that_gaps_through_its_stop_is_kept_not_refused(db_session: Session) -> None:
    """The asymmetry with the backtester, which is the finding.

    `engine._settle` declines to open a position whose fill gapped through the
    intended stop, counting `abandoned_entries`. **A live system cannot**: the
    shares are already bought, and refusing to record the lot would leave us
    holding a position our own model does not know about -- exactly the drift
    reconciliation exists to catch, caused by us.
    """
    driver = _driver(db_session)
    # A stop just below the decision price, then a gap down through it.
    driver.run_session(DAY1, {1: _bar()}, [_candidate(stop="100")])
    outcome = driver.run_session(DAY2, {1: _bar(session_date=DAY2, open_=80, close=81)}, [])

    assert len(outcome.fills) == 1
    assert driver.premise_failed == 1
    lot = driver._lots[1]
    assert lot.current_stop < lot.entry_price, "R would be undefined"
    assert outcome.discrepancies == 0, "the lot was not recorded, so our book drifted"


def test_a_split_restates_both_books_identically(db_session: Session) -> None:
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    before = driver._lots[1].quantity

    outcome = driver.run_session(DAY3, {1: _bar(session_date=DAY3)}, [], {1: Decimal("1.5")})

    assert driver._lots[1].quantity == before * Decimal("1.5")
    assert outcome.discrepancies == 0, "the split moved the two books apart"


def test_a_split_applied_to_only_one_book_is_caught(db_session: Session) -> None:
    """Pins that the split test above is not passing because splits are ignored."""
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])

    # Only the broker is told, as a real corporate action would reach it.
    driver.broker.apply_splits({1: Decimal(2)})  # type: ignore[attr-defined]

    outcome = driver.run_session(DAY3, {1: _bar(session_date=DAY3)}, [])
    assert outcome.halted, "a split the broker applied and we did not went unnoticed"


def test_the_service_reconciles_our_state_not_the_brokers(db_session: Session) -> None:
    """Wired in `__post_init__` so the two cannot be pointed at different books."""
    driver = _driver(db_session)
    # Bound methods are not identity-equal, so compare what the binding is
    # actually asserting: the service reads OUR book, through the driver.
    assert getattr(driver.service.ours, "__self__", None) is driver
    assert driver.service.ours() is not None  # type: ignore[operator]
    assert driver.service.ours().portfolio_id == driver.portfolio_id  # type: ignore[operator]


# ---------------------------------------------------------------------------
# Resuming a session
#
# `Lot` has said since Phase 11 why this is hard: "A broker reports quantity and
# average price. It does not report the high since entry, how many sessions we
# have held, or whether a partial profit was taken — those are ours, and losing
# them would reset the stop ladder on every restart."
#
# Until 2026-11-23 there was nowhere to put those three and no loader, so every
# paper session started flat and the question never arose. Phase 11 is closed on
# *equivalence* — 1,457 of 1,457 fills agreed — and these are about *operation*.
# ---------------------------------------------------------------------------


def _resume_state(**overrides: object) -> PortfolioState:
    position = PositionState(
        position_id=7,
        portfolio_id=1,
        instrument_id=7,
        side=Side.LONG,
        status=PositionStatus.OPEN,
        quantity=Decimal(100),
        average_entry_price=Decimal(100),
        stop_price=Decimal(95),
        opened_on=dt.date(2026, 7, 1),
        initial_stop_price=Decimal(92),
    )
    payload: dict[str, object] = {
        "portfolio_id": 1,
        "as_of": dt.datetime(2026, 8, 14, 21, tzinfo=dt.UTC),
        "cash": Decimal(40_000),
        "equity": Decimal(100_000),
        "positions": (position,),
        "last_prices": {7: Decimal(110)},
    }
    payload.update(overrides)
    return PortfolioState(**payload)  # type: ignore[arg-type]


def test_a_session_resumes_the_book_it_was_given(db_session: Session) -> None:
    """**The feature**: tomorrow continues yesterday instead of starting over."""
    driver = _driver(db_session)
    resumed = LiveShapedSession(
        cycle=driver.cycle,
        service=driver.service,
        broker=driver.broker,
        initial_capital=Decimal(100_000),
        resume_from=_resume_state(),
        ladder_state={
            7: LadderState(highest=Decimal(130), sessions_held=31, partial_profit_taken=True)
        },
    )

    state = resumed.state()

    assert state.cash == Decimal(40_000)
    assert state.position_count == 1
    (held,) = state.open_positions
    assert held.instrument_id == 7
    assert held.stop_price == Decimal(95), "the stop in force, not the initial one"
    assert held.initial_stop_price == Decimal(92)


def test_the_ladder_state_survives_the_restart(db_session: Session) -> None:
    """The three fields a broker cannot report, carried across the boundary.

    A trailing stop resumed from a reset high is looser than the one that was in
    force; a time stop resumed from zero never fires; and a partial profit
    forgotten is one that can be taken twice.
    """
    driver = _driver(db_session)
    resumed = LiveShapedSession(
        cycle=driver.cycle,
        service=driver.service,
        broker=driver.broker,
        initial_capital=Decimal(100_000),
        resume_from=_resume_state(),
        ladder_state={
            7: LadderState(highest=Decimal(130), sessions_held=31, partial_profit_taken=True)
        },
    )

    lot = resumed._lots[7]
    assert lot.highest == Decimal(130), "not reset to the entry price"
    assert lot.sessions_held == 31, "not reset to zero"
    assert lot.partial_profit_taken is True, "not forgotten and taken twice"


def test_a_position_with_no_recorded_high_is_refused_not_defaulted(
    db_session: Session,
) -> None:
    """**Unknown ladder state is refused, not substituted.**

    `positions.highest_since_entry` is nullable so that "nobody recorded this"
    stays distinguishable from a number. Quietly using the entry price would
    resume a trailing stop from a high that never happened, which is looser
    than the stop that was actually in force — a silent loosening of risk on
    every restart.
    """
    driver = _driver(db_session)

    with pytest.raises(ValueError, match="no high-since-entry"):
        LiveShapedSession(
            cycle=driver.cycle,
            service=driver.service,
            broker=driver.broker,
            initial_capital=Decimal(100_000),
            resume_from=_resume_state(),
            ladder_state={},
        )


def test_a_position_with_no_stop_cannot_be_resumed(db_session: Session) -> None:
    """Its risk is undefined, so the ladder has nothing to advance from."""
    driver = _driver(db_session)
    stopless = PositionState(
        position_id=7,
        portfolio_id=1,
        instrument_id=7,
        side=Side.LONG,
        status=PositionStatus.OPEN,
        quantity=Decimal(100),
        average_entry_price=Decimal(100),
        stop_price=None,
        opened_on=dt.date(2026, 7, 1),
        initial_stop_price=None,
    )

    with pytest.raises(ValueError, match="no stop recorded"):
        LiveShapedSession(
            cycle=driver.cycle,
            service=driver.service,
            broker=driver.broker,
            initial_capital=Decimal(100_000),
            resume_from=_resume_state(positions=(stopless,)),
            ladder_state={
                7: LadderState(highest=Decimal(130), sessions_held=1, partial_profit_taken=False)
            },
        )


def test_resuming_a_flat_book_is_not_the_same_as_starting_fresh(
    db_session: Session,
) -> None:
    """``None`` is "start fresh"; an empty portfolio is "resume, holding nothing".

    The difference is the cash: a fresh session starts at `initial_capital`, and
    a resumed flat one starts at whatever the book was left with.
    """
    driver = _driver(db_session)
    resumed = LiveShapedSession(
        cycle=driver.cycle,
        service=driver.service,
        broker=driver.broker,
        initial_capital=Decimal(100_000),
        resume_from=_resume_state(positions=(), cash=Decimal(73_500), last_prices={}),
    )

    assert resumed.state().cash == Decimal(73_500)
    assert resumed.state().open_positions == ()
    assert driver.state().cash == Decimal(100_000), "the fresh driver is untouched"


def test_every_existing_caller_still_starts_flat(db_session: Session) -> None:
    """`resume_from` defaults to None, so nothing that worked before changed."""
    driver = _driver(db_session)

    assert driver.state().cash == Decimal(100_000)
    assert driver.state().open_positions == ()


# -- the stop belongs to one decision ---------------------------------------

DAY4 = dt.date(2015, 6, 4)
DAY5 = dt.date(2015, 6, 5)
DAY6 = dt.date(2015, 6, 8)


def test_a_re_entry_gets_its_own_stop_not_the_first_entrys(db_session: Session) -> None:
    """Found on 2026-11-24 by comparing a paper run against the same run
    stopped and resumed, and it is the reason to run that comparison at all.

    The pending stop was keyed by client order id and looked up by prefix
    match -- first hit, never removed. So the second entry in an instrument
    inherited the first entry's stop, and so did every later one. Over three
    years instrument 1695 was entered four times at prices from 75.60 to 78.91
    and all four got the stop decided for the first: 70.104, between 7.3% and
    11.2% away where 8% was declared.

    The initial stop defines R. A position whose R is a year-old number has a
    risk figure that is wrong in every direction it is used.

    754 of 754 sessions had reconciled clean and both runs agreed on final
    equity. The expected answer arrived; it answered a different question.

    What this pins is the **key**: one pending stop per instrument, overwritten
    by the latest decision. Consuming it on use is a separate invariant and is
    held separately below, because a mutant that only stopped consuming it
    survived this test.
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate(stop="93")])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    assert driver._lots[1].initial_stop == Decimal(93)

    # A close through the stop, so the ladder exits and the lot goes.
    driver.run_session(DAY3, {1: _bar(session_date=DAY3, open_=90, close=90)}, [])
    driver.run_session(DAY4, {1: _bar(session_date=DAY4, open_=90, close=90)}, [])
    assert 1 not in driver._lots, "no exit, so the re-entry under test never happens"

    # Re-entered at a different price, with a different stop.
    driver.run_session(
        DAY5, {1: _bar(session_date=DAY5, open_=90, close=90)}, [_candidate(entry="90", stop="82")]
    )
    driver.run_session(DAY6, {1: _bar(session_date=DAY6, open_=90, close=90)}, [])

    assert 1 in driver._lots, "the second entry never filled, so nothing is under test"
    assert driver._lots[1].initial_stop == Decimal(82), (
        "the re-entry inherited the first entry's stop"
    )


def test_an_unfilled_entrys_stop_is_not_handed_to_a_later_one(db_session: Session) -> None:
    """Two decisions pending in one instrument: the later one is in force.

    A second submission for an instrument not yet filled means the first did
    not fill -- and a stop decided against a price we have since moved away
    from is stale, not a spare. (Since 2026-12-13 an entry may also be an add
    to a holding; its stop is discarded on the fill, tested below.)
    """
    driver = _driver(db_session)
    driver._submit(DAY1, 1, OrderSide.BUY, Decimal(10), candidate=_candidate(stop="93"))
    driver._submit(DAY2, 1, OrderSide.BUY, Decimal(10), candidate=_candidate(stop="81"))

    assert driver._pending_stops == {1: Decimal(81)}


def test_a_stop_is_used_once_and_not_left_for_a_later_fill(db_session: Session) -> None:
    """A stop belongs to one decision, and is consumed by the fill that uses it.

    Keying by instrument and overwriting is what fixes the re-entry above, and
    it is **not** what this holds. This holds the second half: a fill that
    arrives with no decision behind it must reach the fallback stop rather than
    inherit the last one recorded. With the stop merely read instead of popped,
    the fallback becomes unreachable for any instrument ever entered -- and the
    fallback is the only thing standing between a forgotten order and a
    position with no defined risk.
    """
    driver = _driver(db_session)
    driver._submit(DAY1, 1, OrderSide.BUY, Decimal(10), candidate=_candidate(stop="93"))
    first = Fill(
        order_id=1,
        instrument_id=1,
        side=OrderSide.BUY,
        quantity=Decimal(10),
        price=Decimal(100),
        filled_at=dt.datetime.combine(DAY2, dt.time(20), tzinfo=dt.UTC),
    )
    driver._apply_fill(first, DAY2)
    assert driver._lots[1].initial_stop == Decimal(93)
    assert driver._pending_stops == {}, "the stop outlived the decision that made it"

    # The lot goes, as a sell fill would take it, and a buy fill arrives for
    # an order no decision of ours is holding a stop for.
    driver._lots.clear()
    driver._apply_fill(replace(first, order_id=2, price=Decimal(200)), DAY3)

    assert driver._lots[1].initial_stop == Decimal(200) * Decimal("0.92")
    assert driver._lots[1].initial_stop != Decimal(93)


def test_a_partial_profit_is_taken_once_not_every_session(db_session: Session) -> None:
    """The ladder sells a third at 2R once; ``partial_profit_taken`` says it has.

    Until 2026-12-02 the live loop read, persisted and resumed the flag but
    never set it, so a position holding above 2R would have sold another third
    every session. Shown failing against the unfixed loop: a second
    partial-profit sale on the session after the first.
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    (lot,) = driver._lots.values()
    two_r = lot.entry_price + 2 * (lot.entry_price - lot.initial_stop)
    high = (two_r + 3).to_integral_value()

    reasons: list[str] = []
    for day in (DAY3, dt.date(2015, 6, 4), dt.date(2015, 6, 5)):
        driver.run_session(day, {1: _bar(session_date=day, open_=high, close=high)}, [])
        decision = driver.last_decision()
        reasons += [a.reason for a in decision.acted] if decision else []

    assert reasons.count(str(ExitReason.PARTIAL_PROFIT)) == 1
    assert driver._lots[1].partial_profit_taken is True


def _short_candidate(
    instrument_id: int = 1, entry: str = "101", stop: str = "109"
) -> EntryCandidate:
    long = _candidate(instrument_id, entry, stop)
    return replace(long, score=replace(long.score, direction=SignalDirection.SHORT))


def test_a_short_is_opened_stopped_and_covered_with_the_books_agreeing(
    db_session: Session,
) -> None:
    """Added 2026-12-02 (``docs/SHORT_SIDE_DESIGN.md`` §5): the whole path.

    A short candidate is sold short, filled, charged borrow, reconciled, stopped
    out by a rise through its stop, covered, and reconciled flat -- with our
    book and the venue's agreeing at every session, borrow included.
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_short_candidate()])
    (sold,) = driver.last_decision().acted  # type: ignore[union-attr]
    assert sold.side == "sell_short" and sold.reason == "entry_signal"

    second = driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    assert second.discrepancies == 0 and second.borrow > 0
    (held,) = driver.state().open_positions
    assert held.side is Side.SHORT and held.stop_price == Decimal(109)
    assert driver.equity == driver.broker.equity  # type: ignore[attr-defined]

    day4 = dt.date(2015, 6, 4)
    third = driver.run_session(DAY3, {1: _bar(session_date=DAY3, open_=105, close=112)}, [])
    assert third.discrepancies == 0
    (cover,) = driver.last_decision().acted  # type: ignore[union-attr]
    assert (cover.side, cover.reason) == ("buy_to_cover", str(ExitReason.STOP_LOSS))

    fourth = driver.run_session(day4, {1: _bar(session_date=day4, open_=112, close=112)}, [])
    assert fourth.discrepancies == 0 and fourth.positions == 0 and fourth.borrow == 0
    assert driver.equity < Decimal(100_000), "a short stopped out above its entry lost money"
    assert driver.equity == driver.broker.equity  # type: ignore[attr-defined]


def test_a_short_resumes_with_its_low_and_refuses_without_one(db_session: Session) -> None:
    driver = _driver(db_session)
    short = replace(
        _resume_state().positions[0],
        side=Side.SHORT,
        stop_price=Decimal(105),
        initial_stop_price=Decimal(108),
    )
    state = _resume_state(positions=(short,), cash=Decimal(120_000))
    kwargs = {
        "cycle": driver.cycle,
        "service": driver.service,
        "broker": driver.broker,
        "initial_capital": Decimal(100_000),
        "resume_from": state,
    }
    resumed = LiveShapedSession(
        **kwargs,  # type: ignore[arg-type]
        ladder_state={7: LadderState(Decimal(110), 3, False, lowest=Decimal(96))},
    )
    assert resumed._lots[7].side is Side.SHORT and resumed._lots[7].lowest == Decimal(96)
    assert resumed.ladder()[7].lowest == Decimal(96)
    with pytest.raises(ValueError, match="no low-since-entry"):
        LiveShapedSession(
            **kwargs,  # type: ignore[arg-type]
            ladder_state={7: LadderState(Decimal(110), 3, False)},
        )


# -- the state the drawdown halt and the daily loss limit read ----------------


def test_the_driver_states_the_sessions_open_and_its_running_peak(db_session: Session) -> None:
    """Session open is the previous close's equity; the peak never falls.

    Mutants: session open taken after the day's marks (reads today's equity);
    peak never raised. Each caught.
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    up = driver.run_session(DAY2, {1: _bar(session_date=DAY2, open_=101, close=120)}, [])
    down = driver.run_session(DAY3, {1: _bar(session_date=DAY3, open_=120, close=110)}, [])

    state = driver.state()
    assert up.equity > Decimal(100_000) > Decimal(0)
    assert state.session_open_equity == up.equity
    assert state.peak_equity == up.equity
    assert state.equity == down.equity < up.equity


def test_a_resumed_book_keeps_its_recorded_peak_and_opens_at_its_recorded_equity(
    db_session: Session,
) -> None:
    driver = _driver(db_session)
    resumed = LiveShapedSession(
        cycle=driver.cycle,
        service=driver.service,
        broker=driver.broker,
        initial_capital=Decimal(100_000),
        resume_from=_resume_state(peak_equity=Decimal(120_000)),
        ladder_state={
            7: LadderState(highest=Decimal(130), sessions_held=3, partial_profit_taken=False)
        },
    )

    state = resumed.state()

    assert state.peak_equity == Decimal(120_000), "not reset to today's equity"
    assert state.session_open_equity == Decimal(100_000)


def test_a_resumed_book_with_no_recorded_peak_does_not_invent_one(db_session: Session) -> None:
    """Restarting the peak at today's equity would understate every later fall.

    Mutant: raise a ``None`` peak to the first mark. Caught.
    """
    driver = _driver(db_session)
    resumed = LiveShapedSession(
        cycle=driver.cycle,
        service=driver.service,
        broker=driver.broker,
        initial_capital=Decimal(100_000),
        resume_from=_resume_state(),
        ladder_state={
            7: LadderState(highest=Decimal(130), sessions_held=3, partial_profit_taken=False)
        },
    )
    resumed.run_session(dt.date(2026, 8, 17), {7: _bar(7, dt.date(2026, 8, 17))}, [])

    assert resumed.state().peak_equity is None


def test_after_a_bad_day_the_daily_loss_limit_stops_new_entries(db_session: Session) -> None:
    """End to end through the driver, as the paper book runs it (armed 2026-12-08).

    A held name falls from 101 to 30 -- about 4% of a $20,000 account at the
    position the sizer allows, past the 3% limit. The next candidate is
    refused that session, and accepted by an identical driver without the
    rule. An ordinary day must not be refused, which the first assertion
    checks for both drivers.
    """
    from tradeit.risk.contextual import DailyLossRule

    def run(armed: bool) -> list[int]:
        driver = _driver(db_session, cash=20_000)
        if armed:
            engine = driver.cycle.engine
            driver.cycle = replace(
                driver.cycle,
                engine=replace(
                    engine,  # type: ignore[type-var]
                    rule_set=(*engine.rules, DailyLossRule(config=StrategyConfig(name="x").risk)),
                ),
            )
        placed = [driver.run_session(DAY1, {1: _bar()}, [_candidate()]).orders_placed]
        placed.append(
            driver.run_session(
                DAY2, {1: _bar(session_date=DAY2), 2: _bar(2, DAY2)}, [_candidate(2)]
            ).orders_placed
        )
        crash = {
            1: _bar(session_date=DAY3, open_=101, close=30),
            2: _bar(2, DAY3),
            3: _bar(3, DAY3),
        }
        placed.append(driver.run_session(DAY3, crash, [_candidate(3)]).orders_placed)
        return placed

    unarmed, armed = run(False), run(True)

    assert armed[:2] == unarmed[:2] == [1, 1], "an ordinary day is not refused"
    assert armed[2] < unarmed[2], "the day after the fall, no new entry"


# -- held names reach the rules, as in the backtester (2026-12-13) ----------


def test_a_held_name_is_considered_not_dropped(db_session: Session) -> None:
    """The backtester hands a held name to the cycle; so does this now.

    Dropped before deciding, the armed `PyramidRule` never saw an add and a
    Retirement book could not re-buy a name its rebalance picked again.
    Mutant: restore the filter. Caught -- nothing is considered.
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    assert 1 in driver._lots

    driver.run_session(DAY3, {1: _bar(session_date=DAY3)}, [_candidate()])
    decision = driver.last_decision()
    assert decision is not None and decision.considered == 1


def test_an_add_keeps_the_holdings_stop(db_session: Session) -> None:
    """The backtester's `open_lot` merges an add and keeps the lot's stop.

    The add's intended stop is discarded on the fill: left pending, it would
    be handed to the next fresh entry in the instrument. Mutant: do not pop
    it on a merge. Caught.
    """
    driver = _driver(db_session)
    driver._submit(DAY1, 1, OrderSide.BUY, Decimal(10), candidate=_candidate(stop="93"))
    fill = Fill(
        order_id=1,
        instrument_id=1,
        side=OrderSide.BUY,
        quantity=Decimal(10),
        price=Decimal(100),
        filled_at=dt.datetime.combine(DAY2, dt.time(20), tzinfo=dt.UTC),
    )
    driver._apply_fill(fill, DAY2)
    driver._submit(DAY2, 1, OrderSide.BUY, Decimal(5), candidate=_candidate(stop="70"))
    driver._apply_fill(replace(fill, order_id=2, quantity=Decimal(5), price=Decimal(106)), DAY3)

    lot = driver._lots[1]
    assert lot.quantity == Decimal(15)
    assert lot.initial_stop == lot.current_stop == Decimal(93)
    assert driver._pending_stops == {}, "the add's stop outlived its fill"


def test_sold_and_bought_back_in_one_session_is_a_new_holding(db_session: Session) -> None:
    """Exits are placed before entries, so the sale fills first and the
    purchase opens a fresh lot -- its own stop, its own date, a fresh ladder."""
    driver = _driver(db_session)
    driver._submit(DAY1, 1, OrderSide.BUY, Decimal(10), candidate=_candidate(stop="93"))
    buy = Fill(
        order_id=1,
        instrument_id=1,
        side=OrderSide.BUY,
        quantity=Decimal(10),
        price=Decimal(100),
        filled_at=dt.datetime.combine(DAY2, dt.time(20), tzinfo=dt.UTC),
    )
    driver._apply_fill(buy, DAY2)
    driver._lots[1].partial_profit_taken = True

    driver._submit(DAY3, 1, OrderSide.BUY, Decimal(8), candidate=_candidate(stop="88"))
    driver._apply_fill(replace(buy, order_id=2, side=OrderSide.SELL, price=Decimal(95)), DAY4)
    driver._apply_fill(replace(buy, order_id=3, quantity=Decimal(8), price=Decimal(96)), DAY4)

    lot = driver._lots[1]
    assert (lot.quantity, lot.initial_stop, lot.opened_on) == (Decimal(8), Decimal(88), DAY4)
    assert lot.partial_profit_taken is False, "the old holding's ladder carried over"


def test_a_fractional_holding_is_sold_whole(db_session: Session) -> None:
    """A split leaves a fraction; the stop's exit sells all of it.

    Floored, 0.125 of a share stayed open for thirteen years in a swing run,
    holding one of twelve position slots (2026-12-13).
    """
    driver = _driver(db_session)
    driver.run_session(DAY1, {1: _bar()}, [_candidate()])
    driver.run_session(DAY2, {1: _bar(session_date=DAY2)}, [])
    driver.run_session(DAY3, {1: _bar(session_date=DAY3)}, [], {1: Decimal("1.001")})
    held = driver._lots[1].quantity
    assert held != held.to_integral_value(), "no fraction, so nothing is under test"

    driver.run_session(DAY4, {1: _bar(session_date=DAY4, open_=80, close=80)}, [])
    driver.run_session(DAY5, {1: _bar(session_date=DAY5, open_=80, close=80)}, [])

    assert 1 not in driver._lots, "a fraction was left held"
    assert driver.broker.list_positions() == ()  # type: ignore[attr-defined]
