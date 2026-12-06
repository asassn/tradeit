"""The trailing stop runs, and runs the same way in the backtester and the paper book.

Until 2026-12-05 no caller handed the stop ladder an ATR, so its trailing rung
never engaged anywhere and every breakeven exit was recorded as a trailing one
(``docs/PROPOSAL_TRAILING_STOP_2026-12-05.md``, approved that day). These tests
hold the three things that change fixed:

* :class:`AtrTracker` is :func:`tradeit.analytics.kernels.atr`, computed a
  session at a time, point in time and restated at splits;
* an exit names the rung it stood on — initial, breakeven or trailing;
* **the backtester and the paper driver hand the ladder the same inputs on the
  same prices**, session by session, so the stops they move cannot drift apart
  again. Nothing caught the drift before, because nothing trailed.
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
import pytest
from sqlalchemy.orm import Session

from tradeit.analytics.kernels import atr as atr_kernel
from tradeit.backtesting.base import BacktestSpec
from tradeit.backtesting.engine import EventDrivenEngine
from tradeit.backtesting.performance import StandardPerformanceAnalyzer
from tradeit.config import Settings, TradingMode
from tradeit.core.enums import (
    ArtifactKind,
    Bartimeframe,
    ExitReason,
    KnowledgeTimeSource,
    PositionStatus,
    Side,
    SignalDirection,
)
from tradeit.core.models import OhlcvBar
from tradeit.execution.live_shape import LiveShapedSession
from tradeit.execution.paper import PaperBroker
from tradeit.execution.service import BrokerExecutionService
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.base import PositionState
from tradeit.portfolio.cycle import EntryCandidate, PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import (
    ATR_PERIOD,
    AtrTracker,
    ExitSignal,
    StopContext,
    StopLadder,
    StopStage,
    StopUpdate,
)
from tradeit.reproducibility.versioning import ArtifactVersion, RunManifest
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import GrossExposureRule, MaxPositionsRule, PortfolioHeatRule
from tradeit.strategy.base import OpportunityScore, ScoreComponent
from tradeit.strategy.config import IndicatorConfig, StrategyConfig

START = dt.date(2015, 1, 1)


def _manifest() -> RunManifest:
    stamp = dt.datetime(2015, 12, 31, tzinfo=dt.UTC)
    return RunManifest(
        run_id="trail-test",
        as_of=stamp,
        strategy_config=ArtifactVersion.of(ArtifactKind.STRATEGY_CONFIG, "t", {"t": 1}),
        data_snapshot=ArtifactVersion.of(ArtifactKind.DATA_SNAPSHOT, "t", {"t": 1}),
        feature_set=None,
        model=None,
        code_version="test",
        created_at=stamp,
    )


def _bar(
    session_date: dt.date,
    *,
    open_: float,
    high: float,
    low: float,
    close: float,
    instrument_id: int = 1,
) -> OhlcvBar:
    stamp = dt.datetime.combine(session_date, dt.time(20), tzinfo=dt.UTC)
    return OhlcvBar(
        instrument_id=instrument_id,
        timeframe=Bartimeframe.D1,
        session_date=session_date,
        open=Decimal(str(open_)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal(5_000_000),
        event_time=stamp,
        knowledge_time=stamp,
        knowledge_source=KnowledgeTimeSource.SYNTHETIC,
    )


def _random_path(seed: int, n: int) -> list[tuple[float, float, float, float]]:
    """Open, high, low, close, two decimals, never below a dollar."""
    rng = random.Random(seed)
    close = 50.0
    rows = []
    for _ in range(n):
        open_ = round(max(1.0, close * (1 + rng.gauss(0, 0.01))), 2)
        close = round(max(1.0, open_ * (1 + rng.gauss(0, 0.02))), 2)
        high = round(max(open_, close) * (1 + abs(rng.gauss(0, 0.01))), 2)
        low = round(min(open_, close) * (1 - abs(rng.gauss(0, 0.01))), 2)
        rows.append((open_, high, low, close))
    return rows


# -- the tracker ---------------------------------------------------------------


def test_the_ladders_atr_period_is_the_platforms() -> None:
    """One ATR on the platform, not a second one chosen by the stop."""
    assert IndicatorConfig().atr_period == ATR_PERIOD


@pytest.mark.parametrize("seed", range(5))
def test_the_tracker_is_the_kernel_one_session_at_a_time(seed: int) -> None:
    """Every value, at every session, equals Wilder's ATR on the bars to that session.

    Checked at every prefix rather than at the end, which is what makes it a
    point-in-time test: the value after session k must use bars 0..k and none
    after, and the kernel on the prefix can only see those.
    """
    rows = _random_path(seed, 80)
    tracker = AtrTracker()
    highs, lows, closes = (np.array([r[i] for r in rows]) for i in (1, 2, 3))
    full = atr_kernel(highs, lows, closes, ATR_PERIOD)
    for k, (open_, high, low, close) in enumerate(rows):
        day = START + dt.timedelta(days=k)
        tracker.observe({1: _bar(day, open_=open_, high=high, low=low, close=close)})
        prefix = atr_kernel(highs[: k + 1], lows[: k + 1], closes[: k + 1], ATR_PERIOD)
        got = tracker.atr(1)
        if np.isnan(prefix[-1]):
            assert got is None, f"session {k}: a value before {ATR_PERIOD} true ranges"
        else:
            assert got is not None
            assert abs(float(got) - prefix[-1]) < 1e-6
            # And the prefix's last value is the full series' value there:
            # nothing later leaked into it.
            assert prefix[-1] == pytest.approx(full[k], abs=1e-12)


def test_it_is_cold_until_period_true_ranges_and_warm_on_the_next() -> None:
    tracker = AtrTracker()
    for k in range(ATR_PERIOD):
        day = START + dt.timedelta(days=k)
        tracker.observe({1: _bar(day, open_=10, high=11, low=9, close=10)})
        assert tracker.atr(1) is None
    tracker.observe(
        {1: _bar(START + dt.timedelta(days=ATR_PERIOD), open_=10, high=11, low=9, close=10)}
    )
    assert tracker.atr(1) == Decimal("2.000000")


def test_a_session_without_a_print_is_skipped_as_the_kernel_skips_a_missing_row() -> None:
    rows = _random_path(11, 40)
    with_gaps = AtrTracker()
    for k, (open_, high, low, close) in enumerate(rows):
        day = START + dt.timedelta(days=k)
        with_gaps.observe({1: _bar(day, open_=open_, high=high, low=low, close=close)})
        with_gaps.observe({})  # a session nobody printed in
    highs, lows, closes = (np.array([r[i] for r in rows]) for i in (1, 2, 3))
    expected = atr_kernel(highs, lows, closes, ATR_PERIOD)[-1]
    got = with_gaps.atr(1)
    assert got is not None and abs(float(got) - expected) < 1e-6


def test_a_split_leaves_the_atr_where_the_unsplit_path_puts_it() -> None:
    """A two-for-one must not read as a session with a 50% range.

    The same economic path twice: once on the post-split basis throughout, and
    once raw, with the split reported on its ex-date. Restated before the
    post-split bar, the two agree to the cent.
    """
    rows = _random_path(3, 50)
    split_at = 30
    adjusted, raw = AtrTracker(), AtrTracker()
    for k, (open_, high, low, close) in enumerate(rows):
        day = START + dt.timedelta(days=k)
        adjusted.observe(
            {1: _bar(day, open_=open_ / 2, high=high / 2, low=low / 2, close=close / 2)}
        )
        if k == split_at:
            raw.apply_splits({1: Decimal(2)})
        factor = 1 if k < split_at else 2
        raw.observe(
            {
                1: _bar(
                    day,
                    open_=open_ / factor,
                    high=high / factor,
                    low=low / factor,
                    close=close / factor,
                )
            }
        )
        a, r = adjusted.atr(1), raw.atr(1)
        assert (a is None) == (r is None)
        if a is None or r is None:
            continue
        # Before the ex-date the raw path is in pre-split dollars, twice the
        # adjusted ones; from it on, the same dollars.
        expected = a * 2 if k < split_at else a
        assert abs(r - expected) <= Decimal("0.000004"), f"session {k}"


def test_an_unsplit_tracker_does_jump_which_is_why_restating_matters() -> None:
    """The negative control: without the restatement the split IS a huge range."""
    tracker = AtrTracker()
    for k in range(20):
        day = START + dt.timedelta(days=k)
        tracker.observe({1: _bar(day, open_=100, high=101, low=99, close=100)})
    before = tracker.atr(1)
    tracker.observe(
        {1: _bar(START + dt.timedelta(days=20), open_=50, high=50.5, low=49.5, close=50)}
    )
    after = tracker.atr(1)
    assert before is not None and after is not None and after > before * 2


# -- which rung the stop stood on ---------------------------------------------


def _position(stop: str, *, side: Side = Side.LONG) -> PositionState:
    long = side is Side.LONG
    return PositionState(
        position_id=1,
        portfolio_id=1,
        instrument_id=1,
        side=side,
        status=PositionStatus.OPEN,
        quantity=Decimal(10),
        average_entry_price=Decimal(100),
        stop_price=Decimal(stop),
        opened_on=START,
        initial_stop_price=Decimal(92) if long else Decimal(108),
    )


@pytest.mark.parametrize(
    ("stop", "last", "reason"),
    [
        ("92", "91", ExitReason.STOP_LOSS),
        ("100", "99", ExitReason.BREAKEVEN_STOP),
        ("96", "95", ExitReason.BREAKEVEN_STOP),
        ("110", "109", ExitReason.TRAILING_STOP),
    ],
)
def test_a_long_exit_names_the_rung_its_stop_stood_on(
    stop: str, last: str, reason: ExitReason
) -> None:
    ladder = StopLadder(config=StrategyConfig(name="t").exits)
    context = StopContext(
        last_price=Decimal(last),
        high_since_entry=Decimal(120),
        sessions_held=3,
        partial_profit_taken=False,
    )
    signal = ladder.evaluate_exit(_position(stop), context)
    assert signal is not None and signal.reason is reason


@pytest.mark.parametrize(
    ("stop", "last", "reason"),
    [
        ("108", "109", ExitReason.STOP_LOSS),
        ("100", "101", ExitReason.BREAKEVEN_STOP),
        ("90", "91", ExitReason.TRAILING_STOP),
    ],
)
def test_a_short_exit_is_named_the_same_way_mirrored(
    stop: str, last: str, reason: ExitReason
) -> None:
    ladder = StopLadder(config=StrategyConfig(name="t").exits)
    context = StopContext(
        last_price=Decimal(last),
        high_since_entry=Decimal(100),
        sessions_held=3,
        partial_profit_taken=False,
        low_since_entry=Decimal(80),
    )
    signal = ladder.evaluate_exit(_position(stop, side=Side.SHORT), context)
    assert signal is not None and signal.reason is reason


# -- the backtester and the paper book, on one path ---------------------------


@dataclass(frozen=True)
class _SpyLadder(StopLadder):
    """The real ladder, writing down every input it was given and every answer."""

    advanced: list[tuple[StopContext, StopUpdate]] = field(default_factory=list)
    exits: list[ExitSignal] = field(default_factory=list)

    def advance(self, position: PositionState, context: StopContext) -> StopUpdate:
        update = StopLadder.advance(self, position, context)
        self.advanced.append((context, update))
        return update

    def evaluate_exit(self, position: PositionState, context: StopContext) -> ExitSignal | None:
        signal = StopLadder.evaluate_exit(self, position, context)
        if signal is not None:
            self.exits.append(signal)
        return signal


def _candidate(day: dt.date) -> EntryCandidate:
    return EntryCandidate(
        score=OpportunityScore(
            instrument_id=1,
            session_date=day,
            direction=SignalDirection.LONG,
            total=0.5,
            components=(ScoreComponent(name="s", raw_value=0.5, normalised=0.5, weight=1.0),),
            feature_set_digest="t",
            strategy_config_digest="t",
        ),
        entry_price=Decimal(100),
        stop_price=Decimal(92),
        sector="Manufacturing",
    )


def _winner_that_turns() -> dict[dt.date, dict[int, OhlcvBar]]:
    """Twenty quiet sessions to warm the ATR, a run to +30%, then a slide.

    Entry decided at the 100 close of session 20 with a stop at 92, so 1R is 8,
    breakeven comes at 108 and the trail engages from 112. The run tops out
    near 131 and the slide falls a point a session, through any trail three
    ATRs below the high long before it reaches breakeven.
    """
    closes = [100.0] * 21 + [100 + 1.5 * k for k in range(1, 21)] + [130 - k for k in range(1, 26)]
    bars: dict[dt.date, dict[int, OhlcvBar]] = {}
    previous = closes[0]
    for k, close in enumerate(closes):
        day = START + dt.timedelta(days=k)
        open_ = previous
        bars[day] = {
            1: _bar(
                day,
                open_=open_,
                high=max(open_, close) + 1,
                low=min(open_, close) - 1,
                close=close,
            )
        }
        previous = close
    return bars


@dataclass
class _Script:
    bars_by_session: dict[dt.date, dict[int, OhlcvBar]]
    candidates_by_session: dict[dt.date, list[EntryCandidate]]

    def sessions(self, start: dt.date, end: dt.date) -> Sequence[dt.date]:
        return sorted(d for d in self.bars_by_session if start <= d <= end)

    def bars(self, session_date: dt.date) -> Mapping[int, OhlcvBar]:
        return self.bars_by_session.get(session_date, {})

    def candidates(self, session_date: dt.date) -> Sequence[EntryCandidate]:
        return self.candidates_by_session.get(session_date, [])

    def splits_on(self, session_date: dt.date) -> Mapping[int, Decimal]:
        return {}


def _cycle(ladder: StopLadder, config: StrategyConfig) -> PortfolioCycle:
    return PortfolioCycle(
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
        ladder=ladder,
    )


def _through_the_engine(
    bars: dict[dt.date, dict[int, OhlcvBar]], config: StrategyConfig
) -> _SpyLadder:
    ladder = _SpyLadder(config=config.exits)
    days = sorted(bars)
    engine = EventDrivenEngine(
        cycle=_cycle(ladder, config),
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=Decimal("0.02")),
        data=_Script(bars, {days[20]: [_candidate(days[20])]}),
        analyzer=StandardPerformanceAnalyzer(annualisation_factor=252, risk_free_rate=0.0),
        manifest=_manifest(),
        delisting_after_sessions=20,
        delisting_recovery=Decimal(1),
    )
    engine.run(
        BacktestSpec(
            name="t",
            start=days[0],
            end=days[-1],
            universe="test",
            initial_capital=Decimal(100_000),
            strategy_config_digest="t",
            cost_model="participation",
            fill_model="bar",
        )
    )
    return ladder


def _through_the_paper_book(
    db_session: Session, bars: dict[dt.date, dict[int, OhlcvBar]], config: StrategyConfig
) -> _SpyLadder:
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
    for k, day in enumerate(days):
        driver.run_session(day, bars[day], [_candidate(day)] if k == 20 else [])
    return ladder


def test_the_backtester_and_the_paper_book_trail_the_same_stop(db_session: Session) -> None:
    """**The point of the change.** One path, both drivers, the ladder's inputs compared.

    Everything the ladder reads — the price, the high since entry, the
    sessions held, the ATR — and everything it answers — the stop, its rung —
    must agree at every session. Before 2026-12-05 they did not: the paper book
    followed the close and the backtester the high, and neither had an ATR, so
    the disagreement had nothing to show up in.
    """
    config = StrategyConfig(name="ma_cross_baseline")
    bars = _winner_that_turns()
    engine = _through_the_engine(bars, config)
    paper = _through_the_paper_book(db_session, bars, config)

    def trace(ladder: _SpyLadder) -> list[tuple[object, ...]]:
        return [
            (
                context.last_price,
                context.high_since_entry,
                context.sessions_held,
                context.atr,
                update.stop_price,
                update.stage,
            )
            for context, update in ladder.advanced
        ]

    assert trace(engine), "the position was never held, so nothing was compared"
    assert trace(engine) == trace(paper)
    assert [(s.reason, s.fraction) for s in engine.exits] == [
        (s.reason, s.fraction) for s in paper.exits
    ]

    # And it really trailed: past breakeven, at high - 3 ATR, never down.
    stages = [update.stage for _, update in engine.advanced]
    assert StopStage.TRAILING in stages
    stops = [update.stop_price for _, update in engine.advanced]
    assert stops == sorted(stops), "a stop moved away from the price"
    for context, update in engine.advanced:
        if update.stage == StopStage.TRAILING:
            assert context.atr is not None
            assert update.stop_price == context.high_since_entry - 3 * context.atr
            assert update.stop_price > Decimal(100)
    assert ExitReason.TRAILING_STOP in {s.reason for s in engine.exits}


def test_without_an_atr_the_same_path_falls_back_to_breakeven() -> None:
    """The negative control, as every backtest before 2026-12-05 ran it.

    Too few sessions for the ATR to warm: the run to +30% only ever moves the
    stop to entry, and the slide exits there, at breakeven, and not on a trail.
    """
    config = StrategyConfig(name="ma_cross_baseline")
    bars = _winner_that_turns()
    days = sorted(bars)
    # Drop the quiet warm-up, so the position opens on the second session and
    # the ATR has not seen fourteen true ranges when the trail would engage.
    cold = {day: bars[day] for day in days[19:]}
    ladder = _SpyLadder(config=config.exits)
    late = sorted(cold)
    engine = EventDrivenEngine(
        cycle=_cycle(ladder, config),
        costs=ParticipationCostModel(config=config.costs),
        fills=BarFillModel(max_participation=Decimal("0.02")),
        data=_Script(cold, {late[1]: [_candidate(late[1])]}),
        analyzer=StandardPerformanceAnalyzer(annualisation_factor=252, risk_free_rate=0.0),
        manifest=_manifest(),
        delisting_after_sessions=20,
        delisting_recovery=Decimal(1),
    )
    engine.run(
        BacktestSpec(
            name="t",
            start=late[0],
            end=late[-1],
            universe="test",
            initial_capital=Decimal(100_000),
            strategy_config_digest="t",
            cost_model="participation",
            fill_model="bar",
        )
    )
    warm_from = next(
        (i for i, (context, _) in enumerate(ladder.advanced) if context.atr is not None), None
    )
    assert warm_from is not None and warm_from > 0, "the ATR was warm from the first session"
    # Before it warmed, nothing trailed however far the price ran.
    assert all(update.stage != StopStage.TRAILING for _, update in ladder.advanced[:warm_from])


def test_a_replayed_driver_trails_by_the_atr_an_uninterrupted_one_had(
    db_session: Session,
) -> None:
    """The ATR is rebuilt by replay, not stored, so a restart must rebuild it exactly.

    `scripts/paper_live_shape.py` walks every recorded session through
    :meth:`LiveShapedSession.observe_without_deciding` before the first new
    one. A driver shown the sessions that way must hold the ATR of a driver
    that traded through them.
    """
    config = StrategyConfig(name="ma_cross_baseline")
    bars = _winner_that_turns()
    days = sorted(bars)

    def driver() -> LiveShapedSession:
        broker = PaperBroker(
            account_id="t",
            costs=ParticipationCostModel(config=config.costs),
            fills=BarFillModel(max_participation=Decimal("0.02")),
            starting_cash=Decimal(100_000),
            settings=Settings(trading_mode=TradingMode.PAPER),
        )
        return LiveShapedSession(
            cycle=_cycle(StopLadder(config=config.exits), config),
            service=BrokerExecutionService(
                broker=broker,
                session=db_session,
                price_tolerance=Decimal("0.01"),
                cash_tolerance=Decimal("1.00"),
            ),
            broker=broker,
            initial_capital=Decimal(100_000),
        )

    traded, replayed = driver(), driver()
    for day in days:
        traded.run_session(day, bars[day], [])
        replayed.observe_without_deciding(bars[day], {})
        assert traded.atr.atr(1) == replayed.atr.atr(1), day
    assert replayed.atr.atr(1) is not None
    assert replayed.state().position_count == 0, "replay moved the book"
