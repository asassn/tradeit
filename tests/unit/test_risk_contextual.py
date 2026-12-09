"""Tests for the risk rules that take outside evidence at construction.

Each rule's fail-closed behaviour gets a test of its own, because the
permissive alternative is the one that looks fine in every other test: a limit
fed no evidence reports comfortable numbers and constrains nothing.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal

import pytest

from tradeit.core.enums import RiskDecision
from tradeit.portfolio.base import (
    PortfolioState,
    PositionState,
    PositionStatus,
    Side,
    SizingDecision,
)
from tradeit.risk.contextual import (
    UNCLASSIFIED,
    CorrelationRule,
    DailyLossRule,
    DrawdownHaltRule,
    DrawdownScaleRule,
    MatrixCorrelationSource,
    SectorExposureRule,
)
from tradeit.strategy.config import RiskConfig

AS_OF = dt.datetime(2024, 6, 3, 21, 0, tzinfo=dt.UTC)


def _proposal(*, instrument_id: int = 7, quantity: str = "100") -> SizingDecision:
    qty = Decimal(quantity)
    return SizingDecision(
        instrument_id=instrument_id,
        quantity=qty,
        entry_price=Decimal(100),
        stop_price=Decimal(95),
        risk_per_share=Decimal(5),
        risk_amount=qty * 5,
        risk_fraction=Decimal(0),
        notional=qty * 100,
        binding_constraint="risk_per_trade",
    )


def _held(instrument_id: int, *, quantity: str = "100") -> PositionState:
    return PositionState(
        position_id=instrument_id,
        portfolio_id=1,
        instrument_id=instrument_id,
        side=Side.LONG,
        status=PositionStatus.OPEN,
        quantity=Decimal(quantity),
        average_entry_price=Decimal(100),
        stop_price=Decimal(95),
        opened_on=dt.date(2024, 5, 1),
    )


def _portfolio(
    *,
    equity: str = "100000",
    positions: tuple[PositionState, ...] = (),
) -> PortfolioState:
    return PortfolioState(
        portfolio_id=1,
        as_of=AS_OF,
        cash=Decimal(equity),
        equity=Decimal(equity),
        positions=positions,
        last_prices={p.instrument_id: Decimal(100) for p in positions},
    )


class TestSectorExposureRule:
    def test_reduces_to_the_sector_remainder(self) -> None:
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        rule = SectorExposureRule(
            config=RiskConfig(),
            sectors={7: "Financials", 8: "Financials", 9: "Financials"},
        )
        # $20,000 of a $30,000 sector budget is held; $10,000, or 100 shares, remains.
        assessment = rule.evaluate(_proposal(quantity="200"), portfolio)
        assert assessment.decision is RiskDecision.ALLOW_REDUCED
        assert assessment.max_allowed_quantity == Decimal(100)

    def test_a_different_sector_is_unaffected(self) -> None:
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        rule = SectorExposureRule(
            config=RiskConfig(),
            sectors={7: "Energy", 8: "Financials", 9: "Financials"},
        )
        assessment = rule.evaluate(_proposal(quantity="200"), portfolio)
        assert assessment.decision is RiskDecision.ALLOW

    def test_unclassified_names_are_pooled_not_treated_as_separate_sectors(self) -> None:
        """The permissive reading would allow twelve unclassified banks."""
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        rule = SectorExposureRule(config=RiskConfig(), sectors={})
        assessment = rule.evaluate(_proposal(quantity="200"), portfolio)
        assert assessment.decision is RiskDecision.ALLOW_REDUCED
        assert assessment.max_allowed_quantity == Decimal(100)
        assert UNCLASSIFIED in assessment.reason
        assert "pooled" in assessment.reason

    def test_a_classified_proposal_does_not_join_the_unclassified_pool(self) -> None:
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        rule = SectorExposureRule(config=RiskConfig(), sectors={7: "Energy"})
        assessment = rule.evaluate(_proposal(quantity="200"), portfolio)
        assert assessment.decision is RiskDecision.ALLOW


class TestMatrixCorrelationSource:
    def test_lookup_is_symmetric(self) -> None:
        source = MatrixCorrelationSource(values={(1, 2): 0.8})
        assert source.correlation(1, 2) == 0.8
        assert source.correlation(2, 1) == 0.8

    def test_a_missing_pair_is_none_not_zero(self) -> None:
        source = MatrixCorrelationSource(values={(1, 2): 0.8})
        assert source.correlation(1, 3) is None

    def test_an_instrument_is_perfectly_correlated_with_itself(self) -> None:
        assert MatrixCorrelationSource(values={}).correlation(1, 1) == 1.0


class TestCorrelationRule:
    def _rule(self, values: dict[tuple[int, int], float]) -> CorrelationRule:
        return CorrelationRule(config=RiskConfig(), source=MatrixCorrelationSource(values=values))

    def test_an_empty_portfolio_has_no_pair_to_measure(self) -> None:
        assessment = self._rule({}).evaluate(_proposal(), _portfolio())
        assert assessment.decision is RiskDecision.ALLOW

    def test_rejects_a_name_that_moves_with_a_holding(self) -> None:
        portfolio = _portfolio(positions=(_held(8),))
        assessment = self._rule({(7, 8): 0.91}).evaluate(_proposal(), portfolio)
        assert assessment.decision is RiskDecision.REJECT
        assert "0.91" in assessment.reason

    def test_allows_a_genuinely_separate_bet(self) -> None:
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        assessment = self._rule({(7, 8): 0.1, (7, 9): 0.42}).evaluate(_proposal(), portfolio)
        assert assessment.decision is RiskDecision.ALLOW
        assert assessment.measured == 0.42  # the worst pair, not the last

    def test_an_unknown_correlation_blocks(self) -> None:
        """Unmeasured is not uncorrelated."""
        portfolio = _portfolio(positions=(_held(8), _held(9)))
        assessment = self._rule({(7, 8): 0.1}).evaluate(_proposal(), portfolio)
        assert assessment.decision is RiskDecision.REJECT
        assert "UNRESOLVED" in assessment.reason

    def test_adding_to_a_held_name_is_not_blocked_by_self_correlation(self) -> None:
        portfolio = _portfolio(positions=(_held(7),))
        assessment = self._rule({}).evaluate(_proposal(instrument_id=7), portfolio)
        assert assessment.decision is RiskDecision.ALLOW


class TestDrawdownHaltRule:
    def test_halts_at_the_configured_drawdown(self) -> None:
        rule = DrawdownHaltRule(config=RiskConfig(), peak_equity=Decimal(120000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="102000"))
        assert assessment.decision is RiskDecision.REJECT
        assert assessment.measured == 0.15

    def test_allows_just_inside_the_halt(self) -> None:
        rule = DrawdownHaltRule(config=RiskConfig(), peak_equity=Decimal(120000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="103000"))
        assert assessment.decision is RiskDecision.ALLOW

    def test_a_new_high_is_not_a_negative_drawdown(self) -> None:
        rule = DrawdownHaltRule(config=RiskConfig(), peak_equity=Decimal(120000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="130000"))
        assert assessment.measured == 0.0

    def test_the_reason_records_that_open_positions_are_still_managed(self) -> None:
        rule = DrawdownHaltRule(config=RiskConfig(), peak_equity=Decimal(120000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="90000"))
        assert "continue to be managed" in assessment.reason


class TestDailyLossRule:
    def test_stops_new_positions_after_a_bad_day(self) -> None:
        rule = DailyLossRule(config=RiskConfig(), session_open_equity=Decimal(100000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="97000"))
        assert assessment.decision is RiskDecision.REJECT

    def test_allows_a_merely_poor_day(self) -> None:
        rule = DailyLossRule(config=RiskConfig(), session_open_equity=Decimal(100000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="98000"))
        assert assessment.decision is RiskDecision.ALLOW
        assert assessment.measured == 0.02

    def test_a_gain_is_not_a_negative_loss(self) -> None:
        rule = DailyLossRule(config=RiskConfig(), session_open_equity=Decimal(100000))
        assessment = rule.evaluate(_proposal(), _portfolio(equity="104000"))
        assert assessment.measured == 0.0

    def test_a_missing_session_open_is_refused_not_defaulted(self) -> None:
        rule = DailyLossRule(config=RiskConfig(), session_open_equity=Decimal(0))
        assessment = rule.evaluate(_proposal(), _portfolio())
        assert assessment.decision is RiskDecision.REJECT
        assert "undefined" in assessment.reason


class TestDrawdownScaleRule:
    """Size falls with the drawdown instead of stopping (proposed 2026-12-09).

    Full size to 5% below the running peak, a straight line to half size at
    10%, half size beyond -- never zero, so the book cannot be stranded.
    """

    @staticmethod
    def _at(equity: str, quantity: str = "100") -> tuple[RiskDecision, Decimal | None]:
        rule = DrawdownScaleRule(config=RiskConfig())
        state = _tracked(equity, peak="100000", opened=None)
        assessment = rule.evaluate(_proposal(quantity=quantity), state)
        return assessment.decision, assessment.max_allowed_quantity

    def test_full_size_down_to_the_start(self) -> None:
        """Mutant: start the cut at 0%. Caught."""
        assert self._at("95000") == (RiskDecision.ALLOW, None)

    def test_size_falls_in_a_straight_line(self) -> None:
        """Halfway between 5% and 10% is 75% of size. Mutant: step to the floor."""
        assert self._at("92500") == (RiskDecision.ALLOW_REDUCED, Decimal(75))

    def test_half_size_at_and_beyond_the_full_cut(self) -> None:
        assert self._at("90000") == (RiskDecision.ALLOW_REDUCED, Decimal(50))
        assert self._at("60000") == (RiskDecision.ALLOW_REDUCED, Decimal(50))

    def test_never_refuses_for_drawdown_alone(self) -> None:
        """The defect it replaces: the halt stranded the book in cash.

        Mutant: floor at 0. Caught -- a 40% fall refuses instead of halving.
        """
        decision, _ = self._at("60000")
        assert decision is not RiskDecision.REJECT

    def test_a_new_high_is_full_size(self) -> None:
        assert self._at("130000") == (RiskDecision.ALLOW, None)

    def test_a_fractional_proposal_at_full_size_is_not_floored(self) -> None:
        """Mutant: route full size through the whole-share tail. Caught."""
        assert self._at("100000", quantity="10.5") == (RiskDecision.ALLOW, None)

    def test_the_reason_names_the_size(self) -> None:
        rule = DrawdownScaleRule(config=RiskConfig())
        assessment = rule.evaluate(_proposal(), _tracked("90000", peak="100000", opened=None))
        assert "50% of size" in assessment.reason

    def test_an_unknown_peak_is_refused_not_full_size(self) -> None:
        """Mutant: ALLOW when no peak is known. Caught."""
        assessment = DrawdownScaleRule(config=RiskConfig()).evaluate(_proposal(), _portfolio())
        assert assessment.decision is RiskDecision.REJECT
        assert "unknown" in assessment.reason

    def test_the_higher_of_a_known_and_a_running_peak_is_the_peak(self) -> None:
        rule = DrawdownScaleRule(config=RiskConfig(), peak_equity=Decimal(200000))
        assessment = rule.evaluate(_proposal(), _tracked("100000", peak="100000", opened=None))
        assert assessment.max_allowed_quantity == Decimal(50)

    def test_a_zero_floor_is_refused_at_construction(self) -> None:
        """A floor of zero is the halt this rule replaces."""
        with pytest.raises(ValueError, match="floor"):
            DrawdownScaleRule(config=RiskConfig(), floor=Decimal(0))
        with pytest.raises(ValueError, match="start_pct"):
            DrawdownScaleRule(
                config=RiskConfig(), start_pct=Decimal("0.1"), full_cut_pct=Decimal("0.1")
            )


def _tracked(equity: str, *, peak: str | None, opened: str | None) -> PortfolioState:
    return dataclasses.replace(
        _portfolio(equity=equity),
        peak_equity=None if peak is None else Decimal(peak),
        session_open_equity=None if opened is None else Decimal(opened),
    )


class TestRulesReadTheRunningState:
    """Since 2026-12-08 the halt and the daily limit read the book's own state.

    Before, both took their reference only from the constructor, and a rule set
    is built once per run -- so the halt measured drawdown from inception and
    the daily limit measured loss since inception. Neither could be installed.
    """

    def test_the_halt_measures_from_the_running_peak(self) -> None:
        """An account above its start but 15% off its high is halted.

        Mutant: ignore ``portfolio.peak_equity``. Caught -- with no constructor
        peak the rule then refuses as undefined, with a different reason.
        """
        rule = DrawdownHaltRule(config=RiskConfig())
        assessment = rule.evaluate(_proposal(), _tracked("102000", peak="120000", opened=None))
        assert assessment.decision is RiskDecision.REJECT
        assert assessment.measured == 0.15

    def test_the_higher_of_a_known_and_a_running_peak_is_the_peak(self) -> None:
        """A resumed book's earlier high still counts. Mutant: `min`. Caught."""
        rule = DrawdownHaltRule(config=RiskConfig(), peak_equity=Decimal(120000))
        assessment = rule.evaluate(_proposal(), _tracked("102000", peak="105000", opened=None))
        assert assessment.decision is RiskDecision.REJECT

    def test_an_unknown_peak_is_refused_not_waved_through(self) -> None:
        """Mutant: ALLOW when no peak is known. Caught."""
        assessment = DrawdownHaltRule(config=RiskConfig()).evaluate(_proposal(), _portfolio())
        assert assessment.decision is RiskDecision.REJECT
        assert "unknown" in assessment.reason

    def test_the_daily_limit_measures_from_this_sessions_open(self) -> None:
        """Up on inception, down 3% today: stopped.

        Mutant: prefer the constructor's value. Caught -- it reads a 3% gain.
        """
        rule = DailyLossRule(config=RiskConfig(), session_open_equity=Decimal(94000))
        state = _tracked("97000", peak="100000", opened="100000")
        assert rule.evaluate(_proposal(), state).decision is RiskDecision.REJECT

    def test_an_unknown_session_open_is_refused(self) -> None:
        assessment = DailyLossRule(config=RiskConfig()).evaluate(_proposal(), _portfolio())
        assert assessment.decision is RiskDecision.REJECT
        assert "unknown" in assessment.reason
