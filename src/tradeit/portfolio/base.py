"""Interfaces for portfolio state, sizing, and capital allocation.

This is where the platform's central distinction becomes code: an opportunity
score says a stock is attractive; portfolio construction decides whether it is
an attractive *use of this portfolio's capital right now*. The two answers
diverge whenever the portfolio already holds something correlated, whenever
open risk is near its limit, and whenever a better use of the same capital
exists.

Sizing is expressed in **risk**, not dollars. The size of a position is whatever
number of shares puts a fixed fraction of equity at risk between entry and stop.
This is what makes percentage returns compound rather than dollar profits
accumulate, which the brief requires: a position that risks 0.5% of equity risks
0.5% whether equity is $50,000 or $500,000.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol, runtime_checkable

from tradeit.core.enums import PositionStatus, Side, SignalDirection
from tradeit.strategy.base import OpportunityScore


def entry_side(direction: SignalDirection) -> Side | None:
    """The side a candidate scored in ``direction`` would open, or None.

    ``NEUTRAL`` opens nothing. Until 2026-12-02 every candidate was sized as a
    long whatever its direction said; nothing emitted another direction, so
    refusing ``NEUTRAL`` now changes no decision that was ever made.
    """
    if direction is SignalDirection.LONG:
        return Side.LONG
    if direction is SignalDirection.SHORT:
        return Side.SHORT
    return None


@dataclass(frozen=True, slots=True)
class PositionState:
    """An open or closed position as the platform understands it.

    ``stop_price`` is required while a position is open. A position without a
    stop has undefined risk, cannot be sized, cannot be aggregated into
    portfolio heat, and is therefore not a position this system will hold.
    """

    position_id: int
    portfolio_id: int
    instrument_id: int
    side: Side
    status: PositionStatus
    quantity: Decimal
    average_entry_price: Decimal
    stop_price: Decimal | None
    opened_on: dt.date
    closed_on: dt.date | None = None
    realised_pnl: Decimal = Decimal(0)
    #: The stop the position opened with, kept after ``stop_price`` moves.
    #: Without it an R multiple cannot be computed, because R is measured
    #: against the risk originally taken -- a trailed stop would otherwise make
    #: every position look like a smaller and smaller bet the better it did.
    initial_stop_price: Decimal | None = None
    #: A price at which the position leaves regardless of its stop. Optional:
    #: a strategy that exits on a trailing stop alone has no target, and a
    #: default one would be an exit rule nobody chose.
    target_price: Decimal | None = None
    #: Entries made into this position, the initial one included -- which is
    #: why it starts at 1 rather than 0, matching ``Position.pyramid_entries``
    #: in the schema. ``max_pyramid_entries`` is a cap on this number, so its
    #: default of 2 permits one add.
    pyramid_entries: int = 1

    def open_risk(self, last_price: Decimal) -> Decimal:
        """Currency at risk between the current price and the stop.

        Zero once the stop is at or beyond the current price — a position whose
        stop has moved above entry has no downside risk under the stop
        assumption, and counting it toward portfolio heat would wrongly block
        new entries. The assumption itself is optimistic: gaps do not respect
        stops, which is why gap risk is modelled separately in backtesting.
        """
        if self.stop_price is None or self.status is not PositionStatus.OPEN:
            return Decimal(0)
        per_share = (
            last_price - self.stop_price if self.side is Side.LONG else self.stop_price - last_price
        )
        return max(per_share, Decimal(0)) * self.quantity

    def market_value(self, last_price: Decimal) -> Decimal:
        """The position's size in currency, **always positive**, either side.

        A short's quantity is positive and its side says it is short
        (``docs/SHORT_SIDE_DESIGN.md`` §5), so this is the gross figure every
        exposure limit is written against. :meth:`signed_value` is the net one.
        """
        return last_price * self.quantity

    @property
    def sign(self) -> int:
        """+1 for a long, -1 for a short: how a price rise moves this position."""
        return 1 if self.side is Side.LONG else -1

    def signed_value(self, last_price: Decimal) -> Decimal:
        """What the position adds to equity: positive long, negative short."""
        return self.sign * self.market_value(last_price)

    def unrealised_pnl(self, last_price: Decimal) -> Decimal:
        """Profit since entry at ``last_price``. A short gains as price falls."""
        return self.sign * (last_price - self.average_entry_price) * self.quantity


@dataclass(frozen=True, slots=True)
class PortfolioState:
    """A complete, self-consistent snapshot of the portfolio at one instant.

    Passed to sizers and risk rules as a value rather than queried from the
    database by each of them. Two reasons: every rule sees the *same* state
    rather than a slightly different one depending on when it ran, and a
    backtest can construct a state directly without a database at all.
    """

    portfolio_id: int
    as_of: dt.datetime
    cash: Decimal
    equity: Decimal
    positions: tuple[PositionState, ...]
    last_prices: dict[int, Decimal] = field(default_factory=dict)
    #: The highest marked equity this book has reached, this mark included.
    #: ``None`` when the caller does not track it, and then
    #: `risk.contextual.DrawdownHaltRule` refuses rather than measure from a
    #: guessed peak. **Carried on the state rather than given to the rule's
    #: constructor** because a rule set is built once per run: a peak fixed at
    #: construction is drawdown from inception, which stops firing the moment
    #: the account is above where it started (`measure_unarmed_rules.py`).
    peak_equity: Decimal | None = None
    #: Equity at the start of the session being decided -- the previous mark,
    #: because decisions are taken at the close. ``None`` when not tracked, and
    #: `risk.contextual.DailyLossRule` then refuses for the same reason.
    session_open_equity: Decimal | None = None

    @property
    def open_positions(self) -> tuple[PositionState, ...]:
        return tuple(p for p in self.positions if p.status is PositionStatus.OPEN)

    @property
    def position_count(self) -> int:
        return len(self.open_positions)

    def total_open_risk(self) -> Decimal:
        """Sum of per-position risk. The numerator of portfolio heat."""
        return sum(
            (
                p.open_risk(self.last_prices.get(p.instrument_id, p.average_entry_price))
                for p in self.open_positions
            ),
            Decimal(0),
        )

    def heat(self) -> Decimal:
        """Open risk as a fraction of equity.

        The single most important portfolio-level number: it answers "if every
        stop were hit tomorrow, how much of the account is gone?"
        """
        if self.equity <= 0:
            return Decimal(0)
        return self.total_open_risk() / self.equity

    def holds(self, instrument_id: int) -> bool:
        return any(p.instrument_id == instrument_id for p in self.open_positions)

    def short_value(self) -> Decimal:
        """What it would cost to buy back every short at the last price."""
        return sum(
            (
                p.market_value(self.last_prices.get(p.instrument_id, p.average_entry_price))
                for p in self.open_positions
                if p.side is Side.SHORT
            ),
            Decimal(0),
        )

    def buying_power(self) -> Decimal:
        """Cash a new position of either side may use, with no leverage.

        **A short is fully collateralised** (``docs/SHORT_SIDE_DESIGN.md`` §5):
        its sale proceeds sit in ``cash`` but are owed back, and an equal amount
        is held against it, so each short removes twice its value from what can
        be spent. That makes buying power equity less gross exposure -- no
        position, of either side, is funded beyond the book's own equity.

        **For a book with no short it is ``cash`` exactly**, the figure the
        sizer capped longs by before shorts existed, so no long-only decision
        moves. Rejected: Reg T's 150% initial margin, which would let gross
        exposure reach twice equity. Leverage is a risk decision for the owner,
        not a by-product of being able to short.
        """
        return self.cash - 2 * self.short_value()

    def invested_fraction(self) -> Decimal:
        if self.equity <= 0:
            return Decimal(0)
        invested = sum(
            (
                p.market_value(self.last_prices.get(p.instrument_id, p.average_entry_price))
                for p in self.open_positions
            ),
            Decimal(0),
        )
        return invested / self.equity


@dataclass(frozen=True, slots=True)
class SizingDecision:
    """The result of sizing one candidate, with its arithmetic exposed.

    Every intermediate is kept because position size is the number most worth
    auditing after a loss, and "the sizer said 340 shares" is not an answer.
    ``binding_constraint`` names which limit actually determined the size, which
    is what tells you whether the portfolio is risk-constrained,
    liquidity-constrained, or cash-constrained.
    """

    instrument_id: int
    quantity: Decimal
    entry_price: Decimal
    stop_price: Decimal
    risk_per_share: Decimal
    risk_amount: Decimal
    risk_fraction: Decimal
    notional: Decimal
    binding_constraint: str
    rejected: bool = False
    rejection_reason: str | None = None

    @property
    def is_tradable(self) -> bool:
        return not self.rejected and self.quantity > 0


@runtime_checkable
class PositionSizer(Protocol):
    """Turns a candidate and a portfolio state into a share count.

    Implementations must be **monotone in equity**: doubling equity with
    everything else held constant doubles the size. That is what makes returns
    compound in percentage terms, and it is asserted as a property test rather
    than trusted.
    """

    @property
    def name(self) -> str:
        """A stable identifier for this implementation.

        A read-only property rather than ``name: str``. The attribute form
        demands a *settable* member, which no frozen dataclass can offer --
        and every implementation of this protocol is one, because these
        components are stateless and configured once. A mutable attribute
        still satisfies this, so the change only ever admits more.
        """
        ...

    @property
    def parameters(self) -> dict[str, object]: ...

    def size(
        self,
        candidate: OpportunityScore,
        entry_price: Decimal,
        stop_price: Decimal,
        portfolio: PortfolioState,
        average_dollar_volume: Decimal | None = None,
    ) -> SizingDecision: ...


@dataclass(frozen=True, slots=True)
class AllocationCandidate:
    """A candidate paired with its proposed size, ready to be ranked."""

    score: OpportunityScore
    sizing: SizingDecision
    correlation_penalty: float = 0.0
    sector: str | None = None

    @property
    def adjusted_score(self) -> float:
        return self.score.total * (1.0 - self.correlation_penalty)


@runtime_checkable
class AllocationRanker(Protocol):
    """Chooses which candidates get the available capital.

    This is the stage that makes the system a portfolio manager. It sees all
    candidates at once, together with the current portfolio, and must consider
    what the set looks like *as a group*: five names from one sector are one bet
    wearing five tickers, and ranking them independently cannot see that.

    Returns candidates in allocation order — the caller takes them until capital
    or risk budget is exhausted.
    """

    @property
    def name(self) -> str: ...

    @property
    def parameters(self) -> dict[str, object]: ...

    def rank(
        self,
        candidates: Sequence[AllocationCandidate],
        portfolio: PortfolioState,
        correlation: dict[tuple[int, int], float] | None = None,
    ) -> Sequence[AllocationCandidate]:
        """Candidates in allocation order, possibly fewer than were given.

        ``Sequence`` rather than ``list``: a return type is covariant, so a
        protocol promising ``list`` forbids the natural implementation for a
        frozen ranker, which is to return a tuple. ``PortfolioCycle`` only
        iterates the result, so nothing needed the stronger promise — and
        ``OpportunityFitRanker`` already returned a tuple, which typechecked
        solely because no typed caller had yet assigned one to this protocol.
        """
        ...


@dataclass(frozen=True, slots=True)
class RankerRefusal:
    """A candidate the ranker refused, named in the cycle's own vocabulary.

    A ranker is permitted to return fewer candidates than it was given, and a
    refusal is the most consequential thing it can do — yet until this type
    existed the omission was all that reached the caller, so a limit could bind
    with no record of which limit, on what, or at what cost.

    ``reasons`` are plain strings rather than an enum because the cycle must
    carry refusals from any ranker without knowing that ranker's vocabulary.
    ``tradeit.opportunity`` supplies :class:`~tradeit.opportunity.fit.VetoReason`
    values here; another ranker may supply its own. The cycle never interprets
    them, it only passes them on, which is what keeps this package independent
    of the packages that rank for it.
    """

    instrument_id: int
    #: Every binding reason, not merely the first — a candidate refused twice
    #: that reported one reason would make the second limit look slack.
    reasons: tuple[str, ...]
    #: Which ranker refused, so a refusal is attributable when the ranker changes.
    ranker: str
    #: Where it would have placed had it been admissible, 1-based. This is what
    #: makes a limit's cost legible: "forbidden, and would have ranked first".
    standing: int
    detail: str = ""

    def describe(self) -> str:
        named = ", ".join(self.reasons) or "unspecified"
        return (
            f"{self.instrument_id} refused by {self.ranker}: {named} "
            f"(would have ranked {self.standing})"
        )


@runtime_checkable
class ExplainingRanker(Protocol):
    """An :class:`AllocationRanker` that also reports what it refused.

    Optional by design. ``AllocationRanker`` stays the minimum contract so a
    simple ranker needs no extra machinery, and :class:`PortfolioCycle` uses
    this richer one when the ranker it was given implements it.

    **One call returns both** views deliberately. Asking a ranker separately
    for its order and its refusals would rank twice against the same portfolio,
    and two computations can disagree — which is exactly the class of defect
    that produces a plan whose refusals do not match its admissions.
    """

    def rank_explained(
        self,
        candidates: Sequence[AllocationCandidate],
        portfolio: PortfolioState,
        correlation: dict[tuple[int, int], float] | None = None,
    ) -> tuple[Sequence[AllocationCandidate], tuple[RankerRefusal, ...]]: ...
