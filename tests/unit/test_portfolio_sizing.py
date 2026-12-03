"""Tests for risk-based position sizing.

The first test is the one the ``PositionSizer`` protocol asks for by name:
sizing must be **monotone in equity**, because that is what makes returns
compound in percentage terms. The rest assert that each of the five caps can
bind, and that when one does it says so.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from tradeit.portfolio.base import (
    PortfolioState,
    PositionSizer,
    PositionState,
    PositionStatus,
    Side,
)
from tradeit.portfolio.sizing import BindingConstraint, RiskBasedSizer
from tradeit.strategy.base import OpportunityScore, ScoreComponent, SignalDirection
from tradeit.strategy.config import CostConfig, RiskConfig, SizingConfig

AS_OF = dt.datetime(2024, 6, 3, 21, 0, tzinfo=dt.UTC)


def _candidate(instrument_id: int = 7) -> OpportunityScore:
    return OpportunityScore(
        instrument_id=instrument_id,
        session_date=dt.date(2024, 6, 3),
        direction=SignalDirection.LONG,
        total=1.0,
        components=(ScoreComponent(name="trend", raw_value=1.0, normalised=1.0, weight=1.0),),
        feature_set_digest="fs",
        strategy_config_digest="sc",
    )


def _portfolio(
    *,
    equity: Decimal,
    cash: Decimal | None = None,
    positions: tuple[PositionState, ...] = (),
    last_prices: dict[int, Decimal] | None = None,
) -> PortfolioState:
    return PortfolioState(
        portfolio_id=1,
        as_of=AS_OF,
        cash=equity if cash is None else cash,
        equity=equity,
        positions=positions,
        last_prices=last_prices or {},
    )


def _sizer(
    *,
    sizing: SizingConfig | None = None,
    risk: RiskConfig | None = None,
    participation: str = "0.02",
) -> RiskBasedSizer:
    return RiskBasedSizer(
        sizing=sizing or SizingConfig(),
        risk=risk or RiskConfig(),
        max_participation=Decimal(participation),
    )


def _open(
    instrument_id: int,
    *,
    quantity: Decimal,
    entry: Decimal,
    stop: Decimal,
) -> PositionState:
    return PositionState(
        position_id=instrument_id,
        portfolio_id=1,
        instrument_id=instrument_id,
        side=Side.LONG,
        status=PositionStatus.OPEN,
        quantity=quantity,
        average_entry_price=entry,
        stop_price=stop,
        opened_on=dt.date(2024, 5, 1),
    )


def test_satisfies_the_position_sizer_protocol() -> None:
    sizer: PositionSizer = _sizer()
    assert sizer.name == "risk_based"


class TestMonotoneInEquity:
    """The property the protocol docstring requires be asserted, not trusted."""

    @pytest.mark.parametrize("multiple", [2, 3, 5, 10, 100])
    def test_scaling_equity_scales_size_by_the_same_factor(self, multiple: int) -> None:
        # Fractional shares so the property is tested rather than the rounding.
        sizer = _sizer(sizing=SizingConfig(allow_fractional_shares=True))
        base = sizer.size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000")),
        )
        scaled = sizer.size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000") * multiple),
        )
        assert scaled.quantity == base.quantity * multiple

    def test_risk_fraction_is_invariant_to_equity(self) -> None:
        """The same fraction of the account is at risk at every account size.

        This is compounding stated as an invariant: dollar risk grows with the
        account, percentage risk does not.
        """
        sizer = _sizer(sizing=SizingConfig(allow_fractional_shares=True))
        fractions = {
            sizer.size(
                _candidate(),
                Decimal("100"),
                Decimal("95"),
                _portfolio(equity=Decimal(equity)),
            ).risk_fraction
            for equity in ("50000", "100000", "1000000", "10000000")
        }
        assert fractions == {Decimal("0.005")}

    def test_whole_share_rounding_never_exceeds_the_budget(self) -> None:
        """Rounding is downward, so the invariant is an upper bound, not equality."""
        sizer = _sizer()
        for equity in range(10_000, 200_001, 7_919):
            decision = sizer.size(
                _candidate(),
                Decimal("100"),
                Decimal("95"),
                _portfolio(equity=Decimal(equity)),
            )
            if decision.rejected:
                continue
            assert decision.risk_fraction <= Decimal("0.005")
            assert decision.quantity == decision.quantity.to_integral_value()


class TestTheBindingConstraintIsNamed:
    def test_risk_binds_in_the_ordinary_case(self) -> None:
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000")),
        )
        assert decision.binding_constraint == BindingConstraint.RISK
        assert decision.quantity == Decimal(100)  # $500 risk / $5 per share
        assert decision.risk_amount == Decimal(500)
        assert decision.notional == Decimal(10000)

    def test_a_very_tight_stop_is_capped_by_position_size(self) -> None:
        """The risk a tight stop does not measure is the gap through it."""
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal("99.90"),
            _portfolio(equity=Decimal("100000")),
        )
        # Risk alone would allow 5,000 shares ($500 / $0.10); the position cap
        # allows 200.
        assert decision.binding_constraint == BindingConstraint.POSITION
        assert decision.quantity == Decimal(200)

    def test_existing_open_risk_consumes_the_heat_budget(self) -> None:
        held = _open(9, quantity=Decimal(1000), entry=Decimal(50), stop=Decimal("44.20"))
        portfolio = _portfolio(
            equity=Decimal("100000"),
            positions=(held,),
            last_prices={9: Decimal(50)},
        )
        # $5,800 of $6,000 heat is already open; $200 remains.
        assert portfolio.total_open_risk() == Decimal("5800.00")
        decision = _sizer().size(_candidate(), Decimal("100"), Decimal("95"), portfolio)
        assert decision.binding_constraint == BindingConstraint.HEAT
        assert decision.quantity == Decimal(40)  # $200 / $5

    def test_a_full_heat_budget_refuses_the_trade(self) -> None:
        held = _open(9, quantity=Decimal(1000), entry=Decimal(50), stop=Decimal(44))
        portfolio = _portfolio(
            equity=Decimal("100000"),
            positions=(held,),
            last_prices={9: Decimal(50)},
        )
        decision = _sizer().size(_candidate(), Decimal("100"), Decimal("95"), portfolio)
        assert decision.rejected
        assert decision.binding_constraint == BindingConstraint.HEAT
        assert decision.quantity == Decimal(0)

    def test_cash_binds_when_equity_is_mostly_invested(self) -> None:
        portfolio = _portfolio(equity=Decimal("100000"), cash=Decimal("4000"))
        decision = _sizer().size(_candidate(), Decimal("100"), Decimal("95"), portfolio)
        assert decision.binding_constraint == BindingConstraint.CASH
        assert decision.quantity == Decimal(40)

    def test_liquidity_binds_on_a_thin_name(self) -> None:
        decision = _sizer(participation="0.02").size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000")),
            average_dollar_volume=Decimal("200000"),
        )
        # 2% of $200,000 is $4,000, or 40 shares at $100.
        assert decision.binding_constraint == BindingConstraint.LIQUIDITY
        assert decision.quantity == Decimal(40)

    def test_liquidity_is_ignored_when_volume_is_unknown(self) -> None:
        """Absent liquidity data is not a cap of zero, and not a cap of infinity.

        It is simply not applied — but the caller then has no liquidity
        protection, which is why the field is on the signature at all.
        """
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000")),
            average_dollar_volume=None,
        )
        assert decision.binding_constraint == BindingConstraint.RISK


class TestRefusals:
    @pytest.mark.parametrize("stop", ["100", "105"])
    def test_a_stop_at_or_above_entry_is_refused(self, stop: str) -> None:
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal(stop),
            _portfolio(equity=Decimal("100000")),
        )
        assert decision.rejected
        assert decision.quantity == Decimal(0)
        assert decision.rejection_reason is not None
        assert "undefined risk" in decision.rejection_reason

    def test_a_sub_minimum_position_is_refused_rather_than_rounded_up(self) -> None:
        """Rounding up would breach the very cap that produced the size."""
        portfolio = _portfolio(equity=Decimal("100000"), cash=Decimal("400"))
        decision = _sizer().size(_candidate(), Decimal("100"), Decimal("95"), portfolio)
        assert decision.rejected
        assert decision.binding_constraint == BindingConstraint.CASH
        assert decision.rejection_reason is not None
        assert "below the 500.0 minimum" in decision.rejection_reason

    def test_a_position_smaller_than_one_share_is_refused(self) -> None:
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal("100000"), cash=Decimal("50")),
        )
        assert decision.rejected
        assert decision.rejection_reason is not None
        assert "rounds to none" in decision.rejection_reason

    def test_zero_equity_is_refused_rather_than_dividing_by_it(self) -> None:
        decision = _sizer().size(
            _candidate(),
            Decimal("100"),
            Decimal("95"),
            _portfolio(equity=Decimal(0)),
        )
        assert decision.rejected

    def test_a_non_positive_entry_price_is_refused(self) -> None:
        decision = _sizer().size(
            _candidate(),
            Decimal(0),
            Decimal("-5"),
            _portfolio(equity=Decimal("100000")),
        )
        assert decision.rejected


def test_parameters_are_reported_for_the_audit_trail() -> None:
    parameters = _sizer().parameters
    assert parameters["risk_per_trade_pct"] == 0.005
    assert parameters["max_portfolio_heat_pct"] == 0.06
    assert parameters["max_participation"] == "0.02"


class TestRoundTripCostGuard:
    """The guard authorised 2026-09-22, at the numbers that made it necessary.

    §38: equal-dollar sizing bought 20.6 million shares of a security printing
    at $0.0001 and paid $102,911 of commission to hold about $2,000 of it, on
    the way to negative equity. Commission is per share, so the ratio it fails
    on is `commission_per_share / price` -- the share count cancels, and no
    position cap can reach it.
    """

    @staticmethod
    def _guarded(limit: float = 0.01, **cost_overrides: float) -> RiskBasedSizer:
        return RiskBasedSizer(
            sizing=SizingConfig(max_cost_fraction_of_notional=limit, min_position_notional=0),
            risk=RiskConfig(),
            max_participation=Decimal("0.05"),
            costs=CostConfig(**cost_overrides),
        )

    def test_the_sub_penny_position_is_refused(self) -> None:
        sizer = self._guarded()
        decision = sizer.size(
            _candidate(),
            entry_price=Decimal("0.0001"),
            stop_price=Decimal("0.00009"),
            portfolio=_portfolio(equity=Decimal(100_000)),
        )
        assert decision.rejected
        assert decision.binding_constraint == BindingConstraint.COST
        assert decision.quantity == 0

    def test_an_ordinary_price_is_untouched(self) -> None:
        """At $5 the round trip costs 0.36% -- the guard must not bind."""
        sizer = self._guarded()
        decision = sizer.size(
            _candidate(),
            entry_price=Decimal("5.00"),
            stop_price=Decimal("4.60"),
            portfolio=_portfolio(equity=Decimal(100_000)),
        )
        assert not decision.rejected
        assert decision.quantity > 0

    def test_the_ratio_is_price_only_and_does_not_improve_with_size(self) -> None:
        """Why a position cap cannot fix it: the share count cancels."""
        sizer = self._guarded()
        one = sizer.round_trip_cost_fraction(Decimal("0.10"))
        assert one is not None
        # A tenth the equity would buy a tenth the shares and change nothing.
        smaller = RiskBasedSizer(
            sizing=SizingConfig(max_position_pct_of_equity=0.01, min_position_notional=0),
            risk=RiskConfig(),
            max_participation=Decimal("0.05"),
            costs=CostConfig(),
        )
        assert smaller.round_trip_cost_fraction(Decimal("0.10")) == one

    def test_the_implied_floor_is_just_under_a_dollar_ten(self) -> None:
        """2 x 0.005 / p + 8 bps = 1% solves at $1.087, so the guard admits $1.10."""
        sizer = self._guarded()
        assert sizer.round_trip_cost_fraction(Decimal("1.10")) < Decimal("0.01")
        assert sizer.round_trip_cost_fraction(Decimal("1.05")) > Decimal("0.01")

    def test_without_a_cost_model_the_guard_does_not_pretend(self) -> None:
        """No costs configured: it must say nothing rather than assume free trading."""
        sizer = RiskBasedSizer(
            sizing=SizingConfig(), risk=RiskConfig(), max_participation=Decimal("0.05")
        )
        assert sizer.round_trip_cost_fraction(Decimal("0.0001")) is None


def _short_candidate(instrument_id: int = 7) -> OpportunityScore:
    from dataclasses import replace

    return replace(_candidate(instrument_id), direction=SignalDirection.SHORT)


class TestShorts:
    """Added 2026-12-02 (``docs/SHORT_SIDE_DESIGN.md`` §5): a short is sized by
    the same caps as a long, mirrored, and the cash cap is buying power."""

    def test_a_short_is_sized_exactly_as_the_mirrored_long(self) -> None:
        book = _portfolio(equity=Decimal("100000"))
        long = _sizer().size(_candidate(), Decimal("100"), Decimal("95"), book)
        short = _sizer().size(_short_candidate(), Decimal("100"), Decimal("105"), book)
        assert not short.rejected
        assert (short.quantity, short.risk_per_share, short.binding_constraint) == (
            long.quantity,
            long.risk_per_share,
            long.binding_constraint,
        )

    @pytest.mark.parametrize("stop", ["100", "95"])
    def test_a_short_stop_at_or_below_entry_is_refused(self, stop: str) -> None:
        decision = _sizer().size(
            _short_candidate(), Decimal("100"), Decimal(stop), _portfolio(equity=Decimal("100000"))
        )
        assert decision.rejected and "not above entry" in (decision.rejection_reason or "")

    def test_a_neutral_candidate_opens_nothing(self) -> None:
        from dataclasses import replace

        neutral = replace(_candidate(), direction=SignalDirection.NEUTRAL)
        decision = _sizer().size(
            neutral, Decimal("100"), Decimal("95"), _portfolio(equity=Decimal("100000"))
        )
        assert decision.rejected and "opens no position" in (decision.rejection_reason or "")

    def test_a_short_against_a_held_long_is_refused(self) -> None:
        held = _open(7, quantity=Decimal(10), entry=Decimal(100), stop=Decimal(95))
        decision = _sizer().size(
            _short_candidate(7),
            Decimal("100"),
            Decimal("105"),
            _portfolio(equity=Decimal("100000"), positions=(held,)),
        )
        assert decision.rejected and "net against it" in (decision.rejection_reason or "")

    def test_buying_power_is_cash_with_no_short_and_falls_twice_per_short(self) -> None:
        """No leverage: a $10,000 short adds $10,000 to cash and removes $20,000
        from what can be spent, so buying power is equity less gross exposure."""
        long_only = _portfolio(equity=Decimal("100000"), cash=Decimal("60000"))
        assert long_only.buying_power() == Decimal("60000")

        from dataclasses import replace

        short = replace(
            _open(9, quantity=Decimal(100), entry=Decimal(100), stop=Decimal(105)),
            side=Side.SHORT,
        )
        book = _portfolio(
            equity=Decimal("100000"),
            cash=Decimal("110000"),
            positions=(short,),
            last_prices={9: Decimal(100)},
        )
        assert book.buying_power() == Decimal("90000")
        assert short.signed_value(Decimal(100)) == Decimal(-10000)
        assert short.unrealised_pnl(Decimal(90)) == Decimal(1000)

    def test_cash_binds_a_short_through_buying_power(self) -> None:
        """$93,000 of cash, $45,000 of it a short's proceeds: equity $48,000,
        buying power $3,000 -- not the $93,000 a cash cap would have allowed."""
        short = replace_side(_open(9, quantity=Decimal(450), entry=Decimal(100), stop=Decimal(105)))
        book = _portfolio(
            equity=Decimal("48000"),
            cash=Decimal("93000"),
            positions=(short,),
            last_prices={9: Decimal(100)},
        )
        decision = _sizer().size(_short_candidate(7), Decimal("100"), Decimal("101"), book)
        assert decision.binding_constraint == BindingConstraint.CASH
        assert decision.quantity == Decimal(30)


def replace_side(position: PositionState) -> PositionState:
    from dataclasses import replace

    return replace(position, side=Side.SHORT)
