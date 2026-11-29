"""What the rule saw, recorded for the Opportunities screen.

Pinned: the reading is the deciding rule's own state (after split
restatement, not re-derived); a candidate on the screen is one the rule
raised; a security the rule was never shown says why; and the record keeps the
first reading of a session rather than letting a re-run replace it.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from tradeit.backtesting.baselines import MovingAverageCross
from tradeit.core.enums import Bartimeframe, KnowledgeTimeSource, TradingMode
from tradeit.core.models import OhlcvBar
from tradeit.observability.portfolio_record import record_portfolio, record_rule_observations
from tradeit.opportunity.screen import VOLATILITY_SESSIONS, observe_crossover
from tradeit.storage.tables import Base
from tradeit.storage.tables import RuleObservation as Row

START = dt.date(2020, 1, 1)


def _bar(instrument_id: int, day: dt.date, close: float) -> OhlcvBar:
    c = Decimal(str(close))
    moment = dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC)
    return OhlcvBar(
        instrument_id=instrument_id,
        timeframe=Bartimeframe.D1,
        session_date=day,
        open=c,
        high=c,
        low=c,
        close=c,
        volume=Decimal(1000),
        event_time=moment,
        knowledge_time=moment,
        knowledge_source=KnowledgeTimeSource.SYNTHETIC,
    )


def _drive(rule: MovingAverageCross, series: dict[int, list[float]]) -> tuple[dt.date, set[int]]:
    """Feed every series to the rule; return the last day and what it raised then."""
    length = max(len(v) for v in series.values())
    raised: set[int] = set()
    day = START
    for n in range(length):
        day = START + dt.timedelta(days=n)
        bars = {i: _bar(i, day, v[n]) for i, v in series.items() if n < len(v)}
        raised = {c.score.instrument_id for c in rule(day, bars)}
    return day, raised


def _rule() -> MovingAverageCross:
    rule = MovingAverageCross(fast=5, slow=20, stop_pct=Decimal("0.08"))
    rule.splits_on = lambda day: {}
    return rule


def test_the_reading_is_the_rule_s_own_means() -> None:
    rule = _rule()
    # 7 falls then rallies across; 8 is flat; 9 has too little history.
    series = {
        7: [100.0] * 15 + [90.0] * 5 + [120.0] * 2,
        8: [50.0] * 22,
        9: [10.0] * 5,
    }
    day, raised = _drive(rule, series)
    seen = {
        o.instrument_id: o
        for o in observe_crossover(
            rule, day, [7, 8, 9], printed={7, 8}, crossed_up=raised, excluded={}
        )
    }
    closes = series[7][-20:]
    assert seen[7].slow_mean == pytest.approx(Decimal(str(sum(closes) / 20)))
    assert seen[7].fast_mean == pytest.approx(Decimal(str(sum(closes[-5:]) / 5)))
    assert seen[7].crossed_up is (7 in raised)
    assert seen[8].above is False and seen[8].crossed_up is False
    # Warming is not flat: no means, and the history it does hold is counted.
    assert seen[9].fast_mean is None and seen[9].sessions_held == 5
    assert seen[9].printed is False


def test_a_candidate_on_the_screen_is_one_the_rule_raised() -> None:
    rule = _rule()
    day, _ = _drive(rule, {7: [100.0] * 15 + [90.0] * 5 + [120.0] * 2})
    # Told nothing was raised, it records nothing raised, whatever the means say.
    (seen,) = observe_crossover(rule, day, [7], printed={7}, crossed_up=set(), excluded={})
    assert seen.crossed_up is False


def test_the_reading_is_taken_after_split_restatement() -> None:
    rule = MovingAverageCross(fast=5, slow=20, stop_pct=Decimal("0.08"))
    ex = START + dt.timedelta(days=20)
    rule.splits_on = lambda day: {7: Decimal(2)} if day == ex else {}
    day, _ = _drive(rule, {7: [100.0] * 20 + [50.0] * 5})
    (seen,) = observe_crossover(rule, day, [7], printed={7}, crossed_up=set(), excluded={})
    # Restated, every close is 50; a 2-for-1 is not a 50% fall.
    assert seen.slow_mean == Decimal(50)
    assert seen.close == Decimal(50)


def test_a_security_the_rule_was_not_shown_says_why() -> None:
    rule = _rule()
    day, _ = _drive(rule, {7: [100.0] * 25})
    seen = {
        o.instrument_id: o
        for o in observe_crossover(
            rule,
            day,
            [7, 8],
            printed={7},
            crossed_up=set(),
            excluded={8: "an unexplained 17x move"},
        )
    }
    assert seen[8].excluded == "an unexplained 17x move"
    assert seen[8].fast_mean is None and seen[8].volatility_60 is None


def test_volatility_needs_its_whole_window() -> None:
    rule = MovingAverageCross(fast=5, slow=100, stop_pct=Decimal("0.08"))
    rule.splits_on = lambda day: {}
    wobble = [100.0 + (n % 2) for n in range(VOLATILITY_SESSIONS + 1)]
    day, _ = _drive(rule, {7: wobble, 8: wobble[:VOLATILITY_SESSIONS]})
    seen = {
        o.instrument_id: o
        for o in observe_crossover(rule, day, [7, 8], printed={7}, crossed_up=set(), excluded={})
    }
    assert seen[7].volatility_60 is not None and seen[7].volatility_60 > 0
    assert seen[8].volatility_60 is None


def _record(tmp_path: Path) -> tuple[Session, int]:
    engine = create_engine(f"sqlite:///{tmp_path / 'book.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    book = sessionmaker(bind=engine, future=True)()
    row = record_portfolio(
        book,
        name="swing-paper",
        mode=TradingMode.PAPER,
        initial_capital=Decimal(100_000),
        inception_date=START,
    )
    return book, int(row.id)


def test_a_session_s_first_reading_is_kept(tmp_path: Path) -> None:
    book, pid = _record(tmp_path)
    rule = _rule()
    day, raised = _drive(rule, {7: [100.0] * 25, 8: [50.0] * 25})
    first = observe_crossover(rule, day, [7, 8], printed={7, 8}, crossed_up=raised, excluded={})
    assert record_rule_observations(book, pid, first) == 2
    # A re-run of the same session writes nothing and replaces nothing.
    again = observe_crossover(rule, day, [7], printed=set(), crossed_up=set(), excluded={})
    assert record_rule_observations(book, pid, again) == 0
    rows = book.execute(select(Row)).scalars().all()
    assert {(r.instrument_id, r.printed) for r in rows} == {(7, True), (8, True)}


def test_one_session_at_a_time(tmp_path: Path) -> None:
    book, pid = _record(tmp_path)
    rule = _rule()
    day, _ = _drive(rule, {7: [100.0] * 25})
    (today,) = observe_crossover(rule, day, [7], printed={7}, crossed_up=set(), excluded={})
    (yesterday,) = observe_crossover(
        rule, day - dt.timedelta(days=1), [7], printed={7}, crossed_up=set(), excluded={}
    )
    with pytest.raises(ValueError, match="one session at a time"):
        record_rule_observations(book, pid, [today, yesterday])
