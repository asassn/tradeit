"""Tests for the event-driven engine.

``TestNoLookAhead`` is the file's reason for existing. Every other property
here can be wrong and produce a merely inaccurate backtest; a look-ahead leak
produces a *profitable* one, which is the failure that gets acted on.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import pytest

from tradeit.backtesting.base import BacktestSpec
from tradeit.backtesting.engine import EventDrivenEngine, _RunState
from tradeit.backtesting.performance import StandardPerformanceAnalyzer
from tradeit.core.enums import (
    ArtifactKind,
    Bartimeframe,
    ExitReason,
    KnowledgeTimeSource,
)
from tradeit.core.models import OhlcvBar
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.cycle import EntryCandidate, PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopLadder
from tradeit.reproducibility.versioning import ArtifactVersion, RunManifest
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import GrossExposureRule, MaxPositionsRule, PortfolioHeatRule
from tradeit.strategy.base import OpportunityScore, ScoreComponent, SignalDirection
from tradeit.strategy.config import CostConfig, ExitConfig, RiskConfig, SizingConfig

UTC = dt.UTC
START = dt.date(2024, 1, 2)
KNOWN = dt.datetime(2024, 1, 2, 21, tzinfo=UTC)


def _manifest() -> RunManifest:
    return RunManifest(
        run_id="bt-test",
        as_of=dt.datetime(2024, 12, 31, tzinfo=UTC),
        strategy_config=ArtifactVersion.of(
            ArtifactKind.STRATEGY_CONFIG, "baseline", {"risk": 0.005}
        ),
        data_snapshot=ArtifactVersion.of(ArtifactKind.DATA_SNAPSHOT, "eod", {"bars": 1}),
        feature_set=None,
        model=None,
        code_version="test",
        created_at=dt.datetime(2024, 12, 31, tzinfo=UTC),
    )


def _bar(
    instrument_id: int,
    session: dt.date,
    *,
    open_: str,
    high: str | None = None,
    low: str | None = None,
    close: str | None = None,
    volume: str = "10000000",
) -> OhlcvBar:
    o = Decimal(open_)
    c = Decimal(close) if close else o
    h = Decimal(high) if high else max(o, c)
    ll = Decimal(low) if low else min(o, c)
    return OhlcvBar(
        instrument_id=instrument_id,
        timeframe=Bartimeframe.D1,
        session_date=session,
        open=o,
        high=h,
        low=ll,
        close=c,
        volume=Decimal(volume),
        event_time=dt.datetime.combine(session, dt.time(21), tzinfo=UTC),
        knowledge_time=dt.datetime.combine(session, dt.time(21), tzinfo=UTC),
        knowledge_source=KnowledgeTimeSource.SYNTHETIC,
    )


def _candidate(instrument_id: int, entry: str, stop: str) -> EntryCandidate:
    score = OpportunityScore(
        instrument_id=instrument_id,
        session_date=START,
        direction=SignalDirection.LONG,
        total=1.0,
        components=(ScoreComponent(name="t", raw_value=1.0, normalised=1.0, weight=1.0),),
        feature_set_digest="fs",
        strategy_config_digest="sc",
    )
    return EntryCandidate(
        score=score,
        entry_price=Decimal(entry),
        stop_price=Decimal(stop),
        sector="Energy",
    )


@dataclass
class _Script:
    """A scripted SessionData: exactly the bars and candidates a test needs."""

    bars_by_session: dict[dt.date, dict[int, OhlcvBar]]
    candidates_by_session: dict[dt.date, list[EntryCandidate]] = field(default_factory=dict)
    splits_by_session: dict[dt.date, dict[int, Decimal]] = field(default_factory=dict)

    def sessions(self, start: dt.date, end: dt.date) -> Sequence[dt.date]:
        return sorted(d for d in self.bars_by_session if start <= d <= end)

    def bars(self, session_date: dt.date) -> Mapping[int, OhlcvBar]:
        return self.bars_by_session.get(session_date, {})

    def candidates(self, session_date: dt.date) -> Sequence[EntryCandidate]:
        return self.candidates_by_session.get(session_date, [])

    def splits_on(self, session_date: dt.date) -> Mapping[int, Decimal]:
        return self.splits_by_session.get(session_date, {})


def _engine(
    data: _Script,
    *,
    exits: ExitConfig | None = None,
    delisting_after: int = 20,
    recovery: str = "1",
    recovery_by: dict[int, Decimal] | None = None,
    costs: CostConfig | None = None,
) -> EventDrivenEngine:
    sizing = SizingConfig()
    risk = RiskConfig()
    return EventDrivenEngine(
        cycle=PortfolioCycle(
            sizer=RiskBasedSizer(sizing=sizing, risk=risk, max_participation=Decimal("0.05")),
            engine=MostRestrictiveEngine(
                rule_set=(
                    PortfolioHeatRule(config=risk),
                    MaxPositionsRule(config=risk),
                    GrossExposureRule(config=risk),
                ),
                sizing=sizing,
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=exits or ExitConfig()),
        ),
        costs=ParticipationCostModel(config=costs or CostConfig()),
        fills=BarFillModel(max_participation=Decimal("0.10")),
        data=data,
        analyzer=StandardPerformanceAnalyzer(annualisation_factor=252, risk_free_rate=0.0),
        manifest=_manifest(),
        delisting_after_sessions=delisting_after,
        delisting_recovery=Decimal(recovery),
        delisting_recovery_by_instrument=recovery_by or {},
    )


def _spec(days: int = 5) -> BacktestSpec:
    return BacktestSpec(
        name="t",
        start=START,
        end=START + dt.timedelta(days=days),
        universe="test",
        initial_capital=Decimal(100000),
        strategy_config_digest="sc",
        cost_model="participation",
        fill_model="bar",
    )


def _days(n: int) -> list[dt.date]:
    return [START + dt.timedelta(days=i) for i in range(n)]


class TestNoLookAhead:
    def test_a_decision_on_one_session_fills_on_the_next(self) -> None:
        """The rule the whole module is built around."""
        days = _days(4)
        # Decision price 100 on day 0; day 1 opens at a wildly different 150.
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {7: _bar(7, days[1], open_="150", close="150")},
            days[2]: {7: _bar(7, days[2], open_="150", close="150")},
            days[3]: {7: _bar(7, days[3], open_="150", close="150")},
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.trades
        # Filled at day 1's open, not day 0's close.
        assert result.trades[0].entry_price >= Decimal(150)
        assert result.trades[0].entry_date == days[1]

    def test_the_engine_charges_market_impact_on_an_entry(self) -> None:
        """**The term the whole archive was priced without.**

        `_settle` called `costs.estimate(order, reference_bar)` and omitted the
        third argument, so `ParticipationCostModel` -- which computes impact
        only when handed a dollar volume -- returned zero impact on every fill
        the backtester ever produced. The coefficient was configured at 0.1 and
        simply unreachable, so every result on `SIGNAL_SCOREBOARD.md` priced
        orders with no size penalty: 6.5 bps per side where the model intended
        26.5 at the 2% participation cap, a factor of 4.1. Switched on by the
        owner's approval of 2026-10-23, recorded as ADR-0028.

        Asserted by **difference**, against the same run with the coefficient
        zeroed, rather than against a literal cost. A literal would pin today's
        commission and spread settings as well, and would need editing whenever
        either changed -- which is how a cost assertion stops being about the
        thing it was written for.
        """
        days = _days(4)
        # **The bar needs range, and the volume needs to be thin enough to
        # matter.** Two false starts worth recording. Flat bars (OHLC all 100)
        # make this test pass against broken code, because `BarFillModel`
        # clamps the cost-adjusted price back into the bar's range and a range
        # of zero clamps it to the close exactly. And at a $1bn dollar volume
        # participation is about 5e-6, so the impact is real but rounds below
        # the sixth decimal -- true to the model and useless as a test.
        bars = {
            day: {7: _bar(7, day, open_="100", high="110", low="90", close="100", volume="50000")}
            for day in days[:4]
        }

        def _entry_price(coefficient: float) -> Decimal:
            data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
            result = _engine(data, costs=CostConfig(market_impact_coefficient=coefficient)).run(
                _spec()
            )
            assert result.trades, "no trade, so the test says nothing about costs"
            return result.trades[0].entry_price

        charged = _entry_price(0.1)
        free = _entry_price(0.0)

        # The entry price, not `trade.costs`: that field carries commission
        # only -- $1.00, the configured minimum -- while spread and impact are
        # expressed as the price the fill actually happened at. Asserting on
        # `costs` passes against broken code for that reason alone, which is
        # how the first version of this test went green.
        assert charged > free, (
            "zeroing the impact coefficient did not change the entry price, so the "
            "engine is still not passing a dollar volume and the size penalty is "
            "unreachable -- which is the state every archived result was measured in"
        )
        # Sanity on the magnitude: the free price is the 6.5 bps of spread and
        # slippage the archive did pay, and nothing more.
        assert free == Decimal("100.0650"), (
            "the no-impact entry price is not 6.5 bps above the reference, so this "
            "test is no longer measuring what the decision document measured"
        )

    def test_a_candidate_on_the_final_session_never_trades(self) -> None:
        """There is no next session to execute against."""
        days = _days(3)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        data = _Script(bars, {days[-1]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.trades == ()

    def test_the_engine_refuses_a_window_too_short_to_execute_in(self) -> None:
        days = _days(1)
        data = _Script({days[0]: {7: _bar(7, days[0], open_="100")}})
        with pytest.raises(ValueError, match="at least two"):
            _engine(data).run(_spec())


class TestTheLoop:
    def test_an_empty_run_still_produces_a_curve(self) -> None:
        days = _days(4)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        result = _engine(_Script(bars)).run(_spec())
        assert len(result.equity_curve) == 4
        assert all(equity == Decimal(100000) for _, equity in result.equity_curve)
        assert result.metrics is not None
        assert result.metrics.trade_count == 0

    def test_equity_follows_the_position_not_just_the_cash(self) -> None:
        days = _days(4)
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {7: _bar(7, days[1], open_="100", close="100")},
            days[2]: {7: _bar(7, days[2], open_="100", close="120")},
            days[3]: {7: _bar(7, days[3], open_="120", close="120")},
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        marks = dict(result.equity_curve)
        assert marks[days[2]] > marks[days[1]]

    def test_everything_open_at_the_end_is_closed_and_labelled(self) -> None:
        """A last-day winner was not earned, and the exit reason says so."""
        days = _days(4)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.trades
        assert result.trades[-1].exit_reason == str(ExitReason.BACKTEST_END)

    def test_a_halted_session_carries_the_order_rather_than_cancelling_it(self) -> None:
        days = _days(5)
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {},  # no print
            days[2]: {7: _bar(7, days[2], open_="100", close="100")},
            days[3]: {7: _bar(7, days[3], open_="100", close="100")},
            days[4]: {7: _bar(7, days[4], open_="100", close="100")},
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec(days=6))
        assert result.trades
        assert result.trades[0].entry_date == days[2]


class TestCostsAreCharged:
    def test_a_round_trip_at_a_flat_price_loses_money(self) -> None:
        """If it broke even, no cost was applied anywhere."""
        days = _days(4)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.trades
        trade = result.trades[0]
        assert trade.costs > 0
        assert trade.net_pnl < trade.gross_pnl

    def test_the_final_equity_reflects_the_costs_paid(self) -> None:
        days = _days(4)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.equity_curve[-1][1] < Decimal(100000)


class TestExits:
    def test_a_broken_stop_exits_the_position(self) -> None:
        days = _days(5)
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {7: _bar(7, days[1], open_="100", close="100")},
            days[2]: {7: _bar(7, days[2], open_="100", low="90", close="90")},
            days[3]: {7: _bar(7, days[3], open_="90", close="90")},
            days[4]: {7: _bar(7, days[4], open_="90", close="90")},
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec(days=6))
        reasons = {trade.exit_reason for trade in result.trades}
        assert str(ExitReason.STOP_LOSS) in reasons

    def test_each_exit_is_its_own_trade_row(self) -> None:
        """A scaled-out position leaves for several reasons; averaging loses them."""
        days = _days(6)
        # Runs to 2R, taking a partial, then to the end.
        closes = ["100", "100", "115", "120", "120", "120"]
        bars = {
            day: {7: _bar(7, day, open_=close, close=close)}
            for day, close in zip(days, closes, strict=True)
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec(days=7))
        reasons = [trade.exit_reason for trade in result.trades]
        assert str(ExitReason.PARTIAL_PROFIT) in reasons
        assert str(ExitReason.BACKTEST_END) in reasons
        assert len(result.trades) >= 2


class TestResultIntegrity:
    def test_the_manifest_is_the_one_supplied(self) -> None:
        """Not one the engine minted, which would always validate and never replay."""
        days = _days(3)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        manifest = _manifest()
        engine = _engine(_Script(bars))
        engine = dataclasses.replace(engine, manifest=manifest)
        assert engine.run(_spec()).manifest is manifest

    def test_a_thin_result_is_not_trustworthy(self) -> None:
        days = _days(4)
        bars = {d: {7: _bar(7, d, open_="100", close="100")} for d in days}
        result = _engine(_Script(bars)).run(_spec())
        assert not result.trustworthy  # fewer than 30 trades

    def test_r_multiples_are_measured_against_the_entry_stop(self) -> None:
        days = _days(4)
        closes = ["100", "100", "110", "110"]
        bars = {
            day: {7: _bar(7, day, open_=close, close=close)}
            for day, close in zip(days, closes, strict=True)
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data).run(_spec())
        assert result.trades
        assert result.trades[-1].r_multiple is not None
        assert result.trades[-1].r_multiple > 0


class TestCorporateActions:
    """A split changes the share count, not the value of the holding."""

    def _through_a_split(self, ratio: str | None) -> tuple[list, dict]:
        days = _days(6)
        # Price halves on day 3: that is a 2-for-1, not a 50% loss.
        closes = ["100", "100", "100", "50", "50", "50"]
        bars = {
            day: {7: _bar(7, day, open_=close, close=close)}
            for day, close in zip(days, closes, strict=True)
        }
        script = _Script(
            bars,
            {days[0]: [_candidate(7, "100", "80")]},
            {days[3]: {7: Decimal(ratio)}} if ratio else {},
        )
        result = _engine(script).run(_spec(days=7))
        return list(result.equity_curve), {t.exit_reason: t for t in result.trades}

    def test_a_two_for_one_leaves_equity_unchanged(self) -> None:
        curve, _ = self._through_a_split("2")
        before = dict(curve)[_days(6)[2]]
        after = dict(curve)[_days(6)[3]]
        assert after == pytest.approx(before, rel=Decimal("0.001"))

    def test_without_the_split_the_holding_appears_to_halve(self) -> None:
        """The failure this exists to prevent, shown at the level it bites.

        The account only drops about 1.25%, because the position is 2.5% of
        equity -- which is exactly why this bug survives casual inspection of
        an equity curve. The trade record is where it is unmistakable: a
        holding that cost the owner nothing books a 50% loss and a stop-out.
        """
        _, trades = self._through_a_split(None)
        assert str(ExitReason.STOP_LOSS) in trades
        stopped = trades[str(ExitReason.STOP_LOSS)]
        assert stopped.return_pct == pytest.approx(-0.5, abs=0.01)

    def test_with_the_split_the_account_does_not_move(self) -> None:
        curve, _ = self._through_a_split("2")
        before = dict(curve)[_days(6)[2]]
        after = dict(curve)[_days(6)[3]]
        assert abs(after - before) / before < Decimal("0.0001")

    def test_the_two_readings_differ_by_the_whole_position(self) -> None:
        """Same prices, same strategy; the only difference is knowing about the split."""
        with_split, _ = self._through_a_split("2")
        without, _ = self._through_a_split(None)
        assert dict(with_split)[_days(6)[5]] > dict(without)[_days(6)[5]]

    def test_the_stop_survives_the_split_intact(self) -> None:
        """A stop at 80 against a 100 entry is a stop at 40 against a 50 one."""
        _, trades = self._through_a_split("2")
        # The halved price is not a stop breach, so nothing exits early.
        assert set(trades) == {str(ExitReason.BACKTEST_END)}

    def test_a_split_does_not_manufacture_an_r_multiple(self) -> None:
        _, trades = self._through_a_split("2")
        trade = trades[str(ExitReason.BACKTEST_END)]
        assert trade.r_multiple is not None
        assert abs(trade.r_multiple) < 0.1  # the holding is flat, and says so


class TestDelisting:
    """A universe containing companies that failed holds positions that stop."""

    def _run(
        self,
        *,
        recovery: str,
        after: int = 3,
        silence: int = 6,
        recovery_by: dict[int, Decimal] | None = None,
    ) -> object:
        days = _days(4 + silence)
        bars: dict[dt.date, dict[int, OhlcvBar]] = {
            day: {7: _bar(7, day, open_="100", close="100")} for day in days[:4]
        }
        # The company stops printing. Something else keeps the calendar moving.
        for day in days[4:]:
            bars[day] = {9: _bar(9, day, open_="10", close="10")}
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        return _engine(data, delisting_after=after, recovery=recovery, recovery_by=recovery_by).run(
            _spec(days=len(days) + 1)
        )

    def test_a_holding_that_stops_printing_is_closed(self) -> None:
        result = self._run(recovery="1")
        reasons = [t.exit_reason for t in result.trades]  # type: ignore[attr-defined]
        assert str(ExitReason.DELISTED_EXIT) in reasons

    def test_it_is_not_carried_to_the_end_of_the_run(self) -> None:
        """Occupying a slot and a share of heat no real holder still had."""
        result = self._run(recovery="1")
        reasons = [t.exit_reason for t in result.trades]  # type: ignore[attr-defined]
        assert str(ExitReason.BACKTEST_END) not in reasons

    def test_silence_shorter_than_the_threshold_does_not_close_it(self) -> None:
        result = self._run(recovery="1", after=99)
        reasons = [t.exit_reason for t in result.trades]  # type: ignore[attr-defined]
        assert str(ExitReason.DELISTED_EXIT) not in reasons
        assert str(ExitReason.BACKTEST_END) in reasons

    def test_the_recovery_assumption_decides_the_loss(self) -> None:
        """The most consequential number in a survivorship-honest backtest."""
        sold = self._run(recovery="1")
        wiped = self._run(recovery="0")
        sold_trade = next(
            t
            for t in sold.trades
            if t.exit_reason == str(ExitReason.DELISTED_EXIT)  # type: ignore[attr-defined]
        )
        wiped_trade = next(
            t
            for t in wiped.trades
            if t.exit_reason == str(ExitReason.DELISTED_EXIT)  # type: ignore[attr-defined]
        )
        assert sold_trade.exit_price == Decimal(100)
        assert wiped_trade.exit_price == Decimal(0)
        assert wiped_trade.net_pnl < sold_trade.net_pnl

    def test_a_named_holding_takes_its_own_recovery(self) -> None:
        """An acquisition pays the last price whatever the fallback assumes."""
        acquired = self._run(recovery="0", recovery_by={7: Decimal(1)})
        trade = next(
            t
            for t in acquired.trades
            if t.exit_reason == str(ExitReason.DELISTED_EXIT)  # type: ignore[attr-defined]
        )
        assert trade.exit_price == Decimal(100)

    def test_an_unnamed_holding_falls_back_to_the_stated_assumption(self) -> None:
        """Instrument 9 is named; the holding is 7, so the scalar applies."""
        result = self._run(recovery="0", recovery_by={9: Decimal(1)})
        trade = next(
            t
            for t in result.trades
            if t.exit_reason == str(ExitReason.DELISTED_EXIT)  # type: ignore[attr-defined]
        )
        assert trade.exit_price == Decimal(0)

    def test_an_empty_mapping_is_the_previous_behaviour(self) -> None:
        plain = self._run(recovery="0.5")
        mapped = self._run(recovery="0.5", recovery_by={})
        assert plain.trades == mapped.trades  # type: ignore[attr-defined]

    @pytest.mark.parametrize("bad", ["-0.1", "1.5"])
    def test_a_recovery_outside_zero_to_one_is_refused(self, bad: str) -> None:
        with pytest.raises(ValueError, match="must lie in"):
            self._run(recovery="1", recovery_by={7: Decimal(bad)})

    def test_a_total_loss_shows_up_in_the_equity_curve(self) -> None:
        wiped = self._run(recovery="0")
        curve = dict(wiped.equity_curve)  # type: ignore[attr-defined]
        days = sorted(curve)
        assert curve[days[-1]] < Decimal(100000)

    def test_a_quiet_name_does_not_stall_the_whole_session(self) -> None:
        """A stale mark is the last thing known, not a reason to stop deciding."""
        result = self._run(recovery="1", after=99)
        # Trading continued: the position was still managed to the end.
        assert result.equity_curve  # type: ignore[attr-defined]
        assert len(result.equity_curve) == 10  # type: ignore[attr-defined]


class TestGuardsRealDataForced:
    """Both of these were found by running on the corpus, not by design."""

    def test_an_entry_that_gaps_through_its_own_stop_is_abandoned(self) -> None:
        """The premise of the trade no longer holds, so it is not opened.

        Decide at 100 with a stop at 92; the market opens at 85. Opening and
        instantly stopping out would book a loss on a trade nobody would take,
        and the position would have a stop above its entry -- undefined risk
        and no meaningful R.
        """
        days = _days(4)
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {7: _bar(7, days[1], open_="85", low="84", close="86")},
            days[2]: {7: _bar(7, days[2], open_="86", close="86")},
            days[3]: {7: _bar(7, days[3], open_="86", close="86")},
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "92")]})
        result = _engine(data).run(_spec())
        assert result.trades == ()
        assert any("gapped to or through" in w for w in result.warnings)

    def test_an_exit_is_not_filled_into_a_market_that_is_not_printing(self) -> None:
        """Selling at a price nobody quoted is the most flattering fill there is."""
        days = _days(8)
        bars: dict[dt.date, dict[int, OhlcvBar]] = {
            days[0]: {7: _bar(7, days[0], open_="100", close="100")},
            days[1]: {7: _bar(7, days[1], open_="100", close="100")},
            # A close below the stop, then silence: the stop is breached on a
            # mark that no longer has a market behind it.
            days[2]: {7: _bar(7, days[2], open_="100", low="90", close="90")},
        }
        for day in days[3:]:
            bars[day] = {9: _bar(9, day, open_="10", close="10")}
        data = _Script(bars, {days[0]: [_candidate(7, "100", "95")]})
        result = _engine(data, delisting_after=3, recovery="0.5").run(_spec(days=9))
        reasons = [t.exit_reason for t in result.trades]
        # It left as a delisting at the stated recovery, not as a clean stop
        # fill at a price that was never quoted.
        assert str(ExitReason.DELISTED_EXIT) in reasons
        delisted = next(t for t in result.trades if t.exit_reason == str(ExitReason.DELISTED_EXIT))
        assert delisted.exit_price == Decimal(45)  # 90 x 0.5


class TestTheLadderMovesTheStop:
    """The engine must apply the ladder's stop moves, not only its exit signals.

    Until 2026-09-18 it discarded them: every backtest held the initial stop for
    the life of the position, so breakeven and trailing -- both in the default
    ladder -- never happened. A test of the ladder itself (docs/prereg/
    STOP_LADDER_2026-09-18.md) found it by recording 66 partial profits and no
    trailing exit at all.
    """

    def test_a_winner_that_reverses_leaves_near_breakeven_not_at_the_initial_stop(
        self,
    ) -> None:
        # Entry 100, stop 92: 1R = 8. It runs to 110 (past the 1R breakeven
        # trigger), then falls back through 100 on its way to 90.
        days = _days(8)
        closes = ["100", "100", "110", "110", "98", "95", "90", "90"]
        bars = {
            day: {7: _bar(7, day, open_=close, close=close)}
            for day, close in zip(days, closes, strict=True)
        }
        data = _Script(bars, {days[0]: [_candidate(7, "100", "92")]})
        result = _engine(data, exits=ExitConfig(take_partial_profit_at_r=None)).run(_spec(days=9))
        first_exit = min(result.trades, key=lambda t: t.exit_date)
        # The stop sat at breakeven, so the break came at 98 -- a breakeven
        # exit -- not at the initial 92 two sessions later. This asserted
        # TRAILING_STOP until 2026-12-05: the label every breakeven exit wore
        # while no trail had ever run. Eight sessions is too few for an ATR, so
        # nothing here can trail; the invariant was always "the stop moved".
        assert first_exit.exit_reason == str(ExitReason.BREAKEVEN_STOP)
        assert first_exit.exit_price > Decimal(92)


def test_client_order_ids_are_unique_across_sessions() -> None:
    """`orders.client_order_id` is a `unique=True` column, and the engine must honour it.

    Until 2026-10-18 the id was `e-{instrument_id}` alone, so every entry order
    for one instrument over a whole run shared a single id. Nothing inside the
    backtester noticed: it tracks pending orders in a list and never reads the
    id. It matters because that same decision path is what Phase 11 points at a
    broker, where `client_order_id` is the idempotency key -- a second entry in
    the same name would be swallowed as a duplicate submission or rejected.

    Found by replaying the engine's own orders through `PaperBroker`, which
    refused nine of them as "already used for a different order". This test is
    the cheap version of that discovery.
    """
    days = _days(16)
    bars = {day: {1: _bar(1, day, open_="100", high="104", low="99", close="102")} for day in days}
    # Two entries in the same instrument on different sessions.
    candidates = {
        days[1]: [_candidate(1, "102", "94")],
        days[8]: [_candidate(1, "102", "94")],
    }

    seen: list[str] = []

    class _Spy(EventDrivenEngine):
        """Records the ids of orders resting when each session opens.

        A subclass rather than a patched attribute: EventDrivenEngine is a
        frozen slots dataclass, so the instance cannot be monkeypatched -- and
        the subclass is clearer about what it observes.
        """

        def _settle(self, state, bars_arg, session_date):  # type: ignore[no-untyped-def]
            seen.extend(item.order.client_order_id for item in state.pending)
            super()._settle(state, bars_arg, session_date)

    base = _engine(_Script(bars_by_session=bars, candidates_by_session=candidates))
    engine = _Spy(**{f.name: getattr(base, f.name) for f in dataclasses.fields(base)})
    engine.run(dataclasses.replace(_spec(), start=days[0], end=days[-1]))

    assert seen, "no orders rested in any session, so this test asserts nothing"
    # Carried orders legitimately reappear, so the invariant is about the id
    # CARRYING its session, not about the list being free of repeats.
    for order_id in seen:
        assert order_id.count("-") >= 2, f"{order_id!r} carries no session date"
    entry_sessions = {order_id.split("-", 2)[2] for order_id in seen if order_id[0] == "e"}
    assert len(entry_sessions) >= 2, (
        f"two entries on different sessions produced ids for {len(entry_sessions)} "
        f"session(s): {entry_sessions}. They have collapsed to one id."
    )


def _short(instrument_id: int, entry: str, stop: str) -> EntryCandidate:
    long = _candidate(instrument_id, entry, stop)
    return dataclasses.replace(
        long, score=dataclasses.replace(long.score, direction=SignalDirection.SHORT)
    )


class TestShorts:
    """Added 2026-12-02 (``docs/SHORT_SIDE_DESIGN.md`` §5-§6).

    The accounting identity is asserted on every run: final equity is the
    starting capital plus every trade's net result, so a cash entry the trade
    record does not see -- borrow, a proceeds sign, a cover's cost -- fails it.
    """

    @staticmethod
    def _identity(result) -> None:  # type: ignore[no-untyped-def]
        final = result.equity_curve[-1][1]
        # To a millionth of a cent: Decimal division leaves the 28th digit.
        assert abs(final - Decimal(100000) - sum(t.net_pnl for t in result.trades)) < Decimal(
            "1e-8"
        )

    def test_a_falling_short_profits_pays_borrow_and_balances(self) -> None:
        days = _days(6)
        closes = ["100", "100", "96", "92", "90", "90"]
        bars = {
            d: {7: _bar(7, d, open_=c, high=str(Decimal(c) + 1), low=str(Decimal(c) - 1), close=c)}
            for d, c in zip(days, closes, strict=True)
        }
        result = _engine(_Script(bars, {days[0]: [_short(7, "100", "105")]})).run(_spec(6))
        (trade,) = result.trades
        assert trade.side == "short" and trade.exit_reason == str(ExitReason.BACKTEST_END)
        assert trade.gross_pnl == (trade.entry_price - trade.exit_price) * trade.quantity > 0
        assert trade.return_pct > 0 and (trade.r_multiple or 0) > 0
        assert trade.mfe is not None and trade.mae is not None and trade.mfe < trade.mae
        borrow = sum(trade.quantity * Decimal(c) * Decimal("0.03") / 252 for c in closes[1:])
        assert trade.costs > borrow > 0, "borrow is in the trade's costs"
        self._identity(result)

    def test_a_rising_short_is_stopped_out_by_buying_to_cover(self) -> None:
        days = _days(5)
        closes = ["100", "100", "103", "108", "110"]
        bars = {d: {7: _bar(7, d, open_=c, close=c)} for d, c in zip(days, closes, strict=True)}
        result = _engine(_Script(bars, {days[0]: [_short(7, "100", "105")]})).run(_spec(5))
        (trade,) = result.trades
        assert trade.side == "short" and trade.exit_reason == str(ExitReason.STOP_LOSS)
        assert trade.exit_price >= Decimal(108) and trade.net_pnl < 0
        self._identity(result)

    def test_a_short_that_gaps_up_through_its_stop_is_abandoned(self) -> None:
        days = _days(3)
        bars = {
            days[0]: {7: _bar(7, days[0], open_="100")},
            days[1]: {7: _bar(7, days[1], open_="107")},
            days[2]: {7: _bar(7, days[2], open_="107")},
        }
        result = _engine(_Script(bars, {days[0]: [_short(7, "100", "105")]})).run(_spec(3))
        assert result.trades == ()
        assert any("abandoned" in w for w in result.warnings)

    def test_a_delisted_short_covers_at_its_last_price_not_the_recovery(self) -> None:
        """At a recovery of 0 a long in a failed company is worth nothing; the
        same fraction would let a short cover for nothing. It covers at its
        last print instead -- no gain the record cannot show."""
        days = _days(8)
        bars = {d: {7: _bar(7, d, open_="100")} for d in days[:3]}
        bars.update({d: {8: _bar(8, d, open_="50")} for d in days[3:]})
        data = _Script(bars, {days[0]: [_short(7, "100", "105")]})
        result = _engine(data, delisting_after=2, recovery="0").run(_spec(8))
        (trade,) = result.trades
        assert trade.exit_reason == str(ExitReason.DELISTED_EXIT)
        assert trade.exit_price == Decimal(100)
        self._identity(result)


def test_the_state_carries_the_running_peak_and_the_session_open() -> None:
    """What the drawdown halt and the daily loss limit read, session by session.

    Up 10%, then down to 95% of the start: the peak is the high, not the
    start, and the session opened at the previous mark, not at inception.

    Mutants: peak never updated; previous mark taken after the new one.
    Each caught by one assertion.
    """
    state = _RunState(
        BacktestSpec(
            name="peak",
            start=dt.date(2020, 1, 1),
            end=dt.date(2020, 12, 31),
            universe="none",
            initial_capital=Decimal(100000),
            strategy_config_digest="x",
            cost_model="participation",
            fill_model="bar",
        )
    )
    state.cash = Decimal(110000)
    state.mark({}, dt.date(2020, 1, 2))
    state.cash = Decimal(95000)
    state.mark({}, dt.date(2020, 1, 3))

    portfolio = state.portfolio()
    assert portfolio.equity == Decimal(95000)
    assert portfolio.peak_equity == Decimal(110000)
    assert portfolio.session_open_equity == Decimal(110000)
