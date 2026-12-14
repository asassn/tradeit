"""Running the decision loop the way live would run it.

The backtester owns everything: the clock, the book, the fills. That is correct
for a backtest and it is the reason a backtest cannot tell you whether the live
path works, because in live the **broker** owns the book and we own a model of
it that can be wrong.

This module runs the same :class:`~tradeit.portfolio.cycle.PortfolioCycle`
against a broker, with the parts live has and the backtester does not:

* **Our book is an independent model**, updated only from fills the broker
  reports. It is *not* read back from the broker — if it were, reconciliation
  would compare the broker to itself and agree forever, which is the failure
  :class:`~tradeit.execution.service.BrokerExecutionService` refuses to
  perform.
* **Reconciliation runs every session**, and a disagreement halts.
* **Orders go out and may not come back.** An order the venue cancels is simply
  not filled, and our book must not assume otherwise.

What this is for
----------------

Phase 11's components were exercised by replaying the backtester's own orders
through the venue, which proved the two produce identical fills for identical
orders. That is a necessary check and it is not this one: a replay cannot find
a defect in the *loop* — in what we believe we hold, in what we therefore
decide next, in whether a drift is noticed. Only a run where the venue is the
authority can.

Deliberate limits
-----------------

**One lot per instrument.** The backtester's `_RunState` tracks a lot with its
own stop ladder state, entry extremes and sessions held. This keeps the same
shape, so a position added to is averaged rather than held as two lots. A real
broker reports one position per symbol, so this matches what reconciliation can
actually see.

**No intraday clock.** Sessions advance one bar at a time, as the paper venue
does. Nothing here claims to model a trading day.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from tradeit.core.enums import (
    ExitReason,
    OrderSide,
    OrderType,
    PositionStatus,
    RiskDecision,
    Side,
)
from tradeit.core.models import OhlcvBar
from tradeit.execution.base import Fill, OrderRequest
from tradeit.execution.service import BrokerExecutionService
from tradeit.portfolio.base import PortfolioState, PositionState, entry_side
from tradeit.portfolio.cycle import EntryCandidate, PortfolioCycle
from tradeit.portfolio.stops import AtrTracker, StopContext, exit_quantity, stop_rung
from tradeit.risk.engine import SIZER_RULE_NAME

__all__ = [
    "Acted",
    "Declined",
    "LadderState",
    "LiveShapedSession",
    "Lot",
    "SessionDecision",
    "SessionOutcome",
    "StopReading",
]


@dataclass
class Lot:
    """Our model of one holding, and the ladder state the broker does not carry.

    A broker reports quantity and average price. It does not report the high
    since entry, how many sessions we have held, or whether a partial profit
    was taken — those are ours, and losing them would reset the stop ladder on
    every restart. Kept here so what is ours and what is the broker's stay
    visibly separate.
    """

    instrument_id: int
    quantity: Decimal
    entry_price: Decimal
    initial_stop: Decimal
    current_stop: Decimal
    highest: Decimal
    opened_on: dt.date
    sessions_held: int = 0
    partial_profit_taken: bool = False
    #: Long or short (``docs/SHORT_SIDE_DESIGN.md`` §5). Quantity stays
    #: positive either way; this says which way a price move cuts.
    side: Side = Side.LONG
    #: A short's running low since entry, which its trail follows. Kept for
    #: shorts only, so no long's recorded state changes.
    lowest: Decimal | None = None

    @property
    def sign(self) -> int:
        return 1 if self.side is Side.LONG else -1

    @property
    def closing_side(self) -> OrderSide:
        return OrderSide.SELL if self.side is Side.LONG else OrderSide.BUY_TO_COVER

    def tighter(self, proposed: Decimal) -> bool:
        """Whether ``proposed`` is closer to the price than the stop in force."""
        if self.side is Side.LONG:
            return proposed > self.current_stop
        return proposed < self.current_stop


@dataclass(frozen=True, slots=True)
class SessionOutcome:
    """What one session did, including when it did nothing."""

    session_date: dt.date
    fills: tuple[Fill, ...]
    orders_placed: int
    discrepancies: int
    halted: bool
    equity: Decimal
    positions: int
    #: Borrow the venue charged on shorts at this close. Zero with none held.
    borrow: Decimal = Decimal(0)


@dataclass(frozen=True, slots=True)
class Declined:
    """One candidate the session turned down, and which stage did it.

    ``stage`` is the part of the decision path that refused it, because the
    four have different remedies: a ``ranker`` veto is a portfolio-fit limit, a
    ``risk`` rejection is a hard limit such as heat or position count, a
    ``sizing`` rejection is a size too small to be worth placing, and
    ``rounding`` is a size the sizer accepted that came to zero whole shares.
    """

    instrument_id: int
    stage: str
    #: Every reason that bound it, not merely the first.
    reasons: tuple[str, ...]
    score: float
    entry_price: Decimal | None
    stop_price: Decimal | None
    detail: str


@dataclass(frozen=True, slots=True)
class Acted:
    """One order the session sent, and the reason the decision gave for it.

    **Recorded because it was being thrown away.** Until 2026-11-29 every
    order's ``intent`` read "x from live-shaped session" whatever closed the
    position, so a book that sold could not say whether the stop was hit, the
    trailing stop caught up or the time stop ran out -- although the ladder
    had named the reason in its :class:`~tradeit.portfolio.stops.ExitSignal`
    the moment before. The Ask screen answers "why did it sell?" from this,
    and without it the only honest answer was "the record does not say".

    Nothing decided changes: this is what was decided, written down.
    """

    instrument_id: int
    side: str
    quantity: Decimal
    #: For a sale or cover, the ladder's ``ExitReason``; for a buy or a short
    #: sale, ``entry_signal``.
    reason: str
    #: The decision's own sentence: the ladder's detail for a sell, the
    #: sizer's for a buy ("62 shares, bound by risk_per_trade").
    detail: str
    score: float | None = None
    entry_price: Decimal | None = None
    stop_price: Decimal | None = None
    binding_constraint: str | None = None


@dataclass(frozen=True, slots=True)
class StopReading:
    """Where one holding's stop stood at a close, and what the ladder read to put it there.

    **Recorded because it was being overwritten.** The book keeps each
    holding's *current* stop on its ``positions`` row and replaces it every
    session, so until 2026-12-06 a stop raised tonight could not be told from
    one raised a week ago, and "Since the last close" said so rather than
    guessing. Inferring the move afterwards from the trailing formula would be
    a second copy of the ladder; this is the ladder's own output, written down
    the moment it is applied.

    One per holding the ladder was asked about, whether or not its stop moved:
    "did not move" is a recorded fact, not an absence.
    """

    instrument_id: int
    side: str
    #: The close the ladder read.
    last_price: Decimal
    #: The high since entry for a long, the low for a short: what a trail
    #: follows. None only for a short whose low was never recorded, which the
    #: ladder refuses to trail rather than trailing from the high.
    extreme: Decimal | None
    #: The ATR the ladder was handed. None while the security has fewer than
    #: :data:`~tradeit.portfolio.stops.ATR_PERIOD` sessions, when no trail can
    #: engage.
    atr: Decimal | None
    #: Profit in units of the initial risk, at ``last_price``.
    r_multiple: Decimal
    entry_price: Decimal
    initial_stop: Decimal
    #: The stop in force during this session: the one an exit tonight was judged on.
    stop_before: Decimal
    #: The stop in force from the next session.
    stop_after: Decimal
    #: The rung ``stop_after`` stands on (:func:`~tradeit.portfolio.stops.stop_rung`).
    rung: str
    #: The ladder's own sentence for what it proposed.
    note: str
    sessions_held: int
    #: The exit the ladder signalled for this holding at this close, if any.
    exit_reason: str | None = None

    @property
    def moved(self) -> bool:
        return self.stop_after != self.stop_before


@dataclass(frozen=True, slots=True)
class SessionDecision:
    """What one session's decision pass did, including what it turned down.

    Built for **every** session, so that "declined nothing" is a recorded fact
    rather than an absence indistinguishable from "never recorded".
    """

    session_date: dt.date
    #: Candidates that reached the cycle: signalled, priced, and not held.
    considered: int
    entered: int
    exits: int
    declined: tuple[Declined, ...]
    #: Set when the session decided nothing at all, with the reason.
    undecided: str | None = None
    #: Every order sent, with its reason. Empty on a session that sent none.
    acted: tuple[Acted, ...] = ()
    #: Every holding's stop at this close. Empty when nothing was held, and on
    #: a session that decided nothing (``undecided`` says why).
    stops: tuple[StopReading, ...] = ()


@dataclass(frozen=True, slots=True)
class LadderState:
    """What a broker cannot tell us about a holding we already had.

    Read back from ``positions.highest_since_entry``, ``sessions_held`` and
    ``partial_profit_taken`` — the three columns added in migration
    ``0022_position_ladder_state`` for exactly this.
    """

    highest: Decimal
    sessions_held: int
    partial_profit_taken: bool
    #: A short's low since entry (migration ``0026``). None for a long.
    lowest: Decimal | None = None


@dataclass
class LiveShapedSession:
    """Drives the cycle against a broker, holding our own view of the book."""

    cycle: PortfolioCycle
    service: BrokerExecutionService
    broker: object
    portfolio_id: int = 1
    initial_capital: Decimal = Decimal(100_000)
    _cash: Decimal = field(init=False)
    _lots: dict[int, Lot] = field(init=False, default_factory=dict)
    _last_prices: dict[int, Decimal] = field(init=False, default_factory=dict)
    _as_of: dt.datetime = field(init=False)
    _orders: int = field(init=False, default=0)
    #: The stop the latest pending entry was decided with, by instrument.
    #:
    #: Remembered against the DECISION rather than the fill, because the fill
    #: price is not known when the decision is made and the stop was part of
    #: that decision. A stop derived from the fill price instead would quietly
    #: move with slippage.
    #:
    #: **Keyed by instrument and consumed on use**, after a defect found on
    #: 2026-11-24 by comparing an uninterrupted paper run against the same run
    #: stopped and resumed. The key used to be the client order id, and the
    #: lookup was a prefix match that took the first hit and never removed it
    #: -- so the *second* entry in an instrument inherited the *first* entry's
    #: stop, and the third, and the fourth. Over three years instrument 1695
    #: was entered four times at 75.60, 77.80, 78.91 and 76.42 and every one of
    #: them got the stop decided for the first: 70.104, a distance ranging from
    #: 7.3% to 11.2% where 8% was declared. The initial stop defines R, so
    #: every risk figure derived from those positions was wrong.
    #:
    #: Only the restart exposed it: a fresh process starts with this empty, so
    #: its first entry in an instrument got its own stop while the long-running
    #: process did not. 754 of 754 sessions had reconciled clean and the two
    #: runs agreed on final equity -- the expected answer, to a different
    #: question.
    #:
    #: An entry is only submitted for an instrument we do not hold, so at most
    #: one pending stop per instrument can ever be *current*; a second
    #: submission means the first order has not filled and its stop is stale by
    #: definition, which is why this overwrites rather than accumulates.
    _pending_stops: dict[int, Decimal] = field(init=False, default_factory=dict)
    #: Where a stop goes when the decision's own stop cannot be used.
    #:
    #: A fraction of the fill price. Only reached when an entry gapped
    #: through its intended stop, or when no stop was recorded for the order.
    _fallback_stop: Decimal = field(init=False, default=Decimal("0.92"))
    #: Entries whose fill gapped through the stop they were decided with.
    #:
    #: The backtester refuses these outright. A live system cannot, because
    #: the shares are already bought -- so they are counted and reported
    #: rather than hidden, and a large number means the stop is too tight
    #: for the universe's overnight behaviour.
    premise_failed: int = field(init=False, default=0)
    #: The latest session's decision pass, for a recorder to write down.
    _decision: SessionDecision | None = field(init=False, default=None)
    #: A previously recorded book to continue from, instead of starting flat.
    #:
    #: Optional, because a backtest and the first session of a paper run both
    #: legitimately start from nothing — and because every existing caller
    #: starts flat and must keep doing so. ``None`` is "start fresh"; an empty
    #: portfolio is "resume a book that holds nothing", and the two are
    #: different instructions.
    resume_from: PortfolioState | None = None
    #: Ladder state per instrument, keyed by instrument id.
    #:
    #: Carried **beside** ``resume_from`` rather than inside it, because
    #: ``PortfolioState`` is the domain value the backtester and the risk layer
    #: both consume and it must not grow execution-only fields. A position in
    #: ``resume_from`` with no entry here is refused, not defaulted.
    ladder_state: dict[int, LadderState] = field(default_factory=dict)
    #: The stop each entry still in flight at the restart was decided with.
    #:
    #: The counterpart of :meth:`intended_stops`. Without it a restored entry
    #: that fills after the restart is given the fallback stop -- a fixed
    #: fraction of the fill price, decided for no trade -- and R is wrong for
    #: the life of the position.
    pending_stops: dict[int, Decimal] = field(default_factory=dict)
    #: The ladder's ATR, for every security this driver has been shown.
    #:
    #: **Rebuilt by replay, never stored**: a resumed run walks every session
    #: from its warm-up through :meth:`observe_without_deciding`, as it walks
    #: them through the signal, so the ATR a restarted book trails by is the one
    #: an uninterrupted book would have. Storing it instead would need a column
    #: per security and could only drift from the bars it summarises.
    atr: AtrTracker = field(default_factory=AtrTracker)
    #: The highest equity this book has marked, and its equity at the start of
    #: the session being decided (the previous close). Read by the drawdown
    #: halt and the daily loss limit through `PortfolioState`. A resumed book
    #: with no recorded peak keeps ``None`` rather than restart the peak at
    #: today's equity, which would understate every later drawdown.
    _peak: Decimal | None = field(init=False, default=None)
    _session_open: Decimal | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._cash = self.initial_capital
        self._as_of = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
        self._peak = self.initial_capital
        self._session_open = self.initial_capital
        if self.pending_stops and self.resume_from is None:
            raise ValueError(
                "pending stops belong to orders in flight at a restart, and there is no "
                "restart without a book to resume"
            )
        if self.resume_from is not None:
            self._adopt(self.resume_from)
            self._pending_stops.update(self.pending_stops)
        # The service reconciles OUR state, which it reads through this
        # callable. Wired here rather than by the caller so the two cannot be
        # pointed at different books by accident.
        self.service.ours = self.state

    def _adopt(self, state: PortfolioState) -> None:
        """Continue from a recorded book rather than starting flat.

        **The ladder state is the whole difficulty.** ``Lot`` keeps a running
        high, a session count and whether a partial profit was taken, and says
        plainly that "losing them would reset the stop ladder on every
        restart". A trailing stop resumed from a reset high is looser than the
        one that was in force and a time stop resumed from zero never fires, so
        a position whose ladder state was never recorded is **refused rather
        than resumed with defaults**: `positions.highest_since_entry` is
        nullable precisely so that "nobody recorded this" stays distinguishable
        from a number.

        The caller's options for such a position are to re-derive the high from
        prices or to decline to resume. Quietly substituting the entry price
        would be a third that looks like the first.
        """
        self._cash = state.cash
        self._as_of = state.as_of
        self._last_prices = dict(state.last_prices)
        self._peak = state.peak_equity
        self._session_open = state.equity
        for position in state.open_positions:
            if position.stop_price is None or position.initial_stop_price is None:
                raise ValueError(
                    f"cannot resume instrument {position.instrument_id}: no stop recorded, "
                    "so its risk is undefined and the ladder has nothing to advance from"
                )
            high = self.ladder_state.get(position.instrument_id)
            if high is None:
                raise ValueError(
                    f"cannot resume instrument {position.instrument_id}: no high-since-entry "
                    "recorded, and a trailing stop resumed from a reset high is looser than "
                    "the one that was in force. Re-derive it from prices or decline to resume"
                )
            if position.side is Side.SHORT and high.lowest is None:
                raise ValueError(
                    f"cannot resume instrument {position.instrument_id}: it is short and no "
                    "low-since-entry is recorded, which its trail follows"
                )
            self._lots[position.instrument_id] = Lot(
                instrument_id=position.instrument_id,
                quantity=position.quantity,
                entry_price=position.average_entry_price,
                initial_stop=position.initial_stop_price,
                current_stop=position.stop_price,
                highest=high.highest,
                opened_on=position.opened_on,
                sessions_held=high.sessions_held,
                partial_profit_taken=high.partial_profit_taken,
                side=position.side,
                lowest=high.lowest if position.side is Side.SHORT else None,
            )

    # -- our model of the book ----------------------------------------------

    def ladder(self) -> dict[int, LadderState]:
        """The ladder state of every holding, for writing down.

        The exact counterpart of the ``ladder_state`` argument: what
        :meth:`_adopt` consumes is what this produces, so a session written by
        one and resumed by the other round-trips. Returned as a plain dict
        rather than exposing ``_lots``, because the lots are mutable and a
        caller holding one could move a stop by assignment.
        """
        return {
            lot.instrument_id: LadderState(
                highest=lot.highest,
                sessions_held=lot.sessions_held,
                partial_profit_taken=lot.partial_profit_taken,
                lowest=lot.lowest,
            )
            for lot in self._lots.values()
        }

    def intended_stops(self) -> dict[int, Decimal]:
        """The stop each unfilled entry was decided with, for writing down."""
        return dict(self._pending_stops)

    @property
    def equity(self) -> Decimal:
        total = self._cash
        for lot in self._lots.values():
            price = self._last_prices.get(lot.instrument_id, lot.entry_price)
            total += lot.sign * lot.quantity * price
        return total

    def state(self, portfolio_id: int | None = None) -> PortfolioState:
        """Our view, as the risk and allocation layers expect it."""
        del portfolio_id
        return PortfolioState(
            portfolio_id=self.portfolio_id,
            as_of=self._as_of,
            cash=self._cash,
            equity=self.equity,
            positions=tuple(
                PositionState(
                    position_id=lot.instrument_id,
                    portfolio_id=self.portfolio_id,
                    instrument_id=lot.instrument_id,
                    side=lot.side,
                    status=PositionStatus.OPEN,
                    quantity=lot.quantity,
                    average_entry_price=lot.entry_price,
                    stop_price=lot.current_stop,
                    opened_on=lot.opened_on,
                    initial_stop_price=lot.initial_stop,
                )
                for lot in sorted(self._lots.values(), key=lambda item: item.instrument_id)
            ),
            last_prices=dict(self._last_prices),
            peak_equity=self._peak,
            session_open_equity=self._session_open,
        )

    # -- one session ---------------------------------------------------------

    def observe_without_deciding(
        self, bars: Mapping[int, OhlcvBar], splits: Mapping[int, Decimal] | None = None
    ) -> None:
        """Show the ATR a session the book does not trade: warm-up and replay.

        Touches nothing else. The book's own state comes from the record, and a
        replayed session that moved a lot would be a second, unrecorded session.
        """
        if splits:
            self.atr.apply_splits(splits)
        self.atr.observe(bars)

    def run_session(
        self,
        session_date: dt.date,
        bars: Mapping[int, OhlcvBar],
        candidates: Sequence[EntryCandidate],
        splits: Mapping[int, Decimal] | None = None,
    ) -> SessionOutcome:
        """Advance one session: splits, fills, our book, reconcile, decide.

        The order is the live order and it is not interchangeable. Splits
        restate before anything is priced; yesterday's orders meet today's
        prices before we decide; reconciliation happens **before** deciding,
        because deciding on a book known to be wrong is the thing the halt
        exists to prevent.
        """
        self._as_of = dt.datetime.combine(session_date, dt.time(20, 0), tzinfo=dt.UTC)
        # Cleared first, so a session that raises part-way never hands its
        # recorder the previous session's decision under this session's date.
        self._decision = None
        # Before anything moves: the book marked at the previous close is this
        # session's opening equity, which the daily loss limit measures from.
        self._session_open = self.equity

        if splits:
            self.broker.apply_splits(splits)  # type: ignore[attr-defined]
            self._apply_splits(splits)
            self.atr.apply_splits(splits)

        fills = self.broker.advance(session_date, dict(bars))  # type: ignore[attr-defined]
        for fill in fills:
            self._apply_fill(fill, session_date)

        for instrument_id, bar in bars.items():
            self._last_prices[instrument_id] = bar.close
        for lot in self._lots.values():
            lot.sessions_held += 1
            # The bar's HIGH, as the backtester and the ladder's own definition
            # use (`StopContext`): a trail follows the intraday extreme. This
            # read the close until 2026-12-05, which made no difference while
            # no trail ran and would have once one did. A session with no print
            # moves neither extreme.
            printed = bars.get(lot.instrument_id)
            if printed is not None and printed.high > lot.highest:
                lot.highest = printed.high
            if printed is not None and lot.lowest is not None and printed.low < lot.lowest:
                lot.lowest = printed.low
        self.atr.observe(bars)
        # Borrow is account activity, reported by the venue as fills are, and
        # applied the same way: computing it again here would be a second copy
        # of the rate that could drift from the venue's.
        borrow = sum(getattr(self.broker, "session_borrow", {}).values(), Decimal(0))
        self._cash -= borrow
        if self._peak is not None:
            self._peak = max(self._peak, self.equity)

        discrepancies = self.service.reconcile(self.portfolio_id, session_date=session_date)
        placed = 0
        if not discrepancies:
            placed = self._decide(session_date, bars, candidates)
        else:
            self._decision = SessionDecision(
                session_date=session_date,
                considered=0,
                entered=0,
                exits=0,
                declined=(),
                undecided=(
                    f"reconciliation found {len(discrepancies)} discrepancies; nothing is "
                    "decided against a book known to be wrong"
                ),
            )

        return SessionOutcome(
            session_date=session_date,
            fills=tuple(fills),
            orders_placed=placed,
            discrepancies=len(discrepancies),
            halted=self.service.is_halted(self.portfolio_id),
            equity=self.equity,
            positions=len(self._lots),
            borrow=borrow,
        )

    def _decide(
        self,
        session_date: dt.date,
        bars: Mapping[int, OhlcvBar],
        candidates: Sequence[EntryCandidate],
    ) -> int:
        state = self.state()
        contexts: dict[int, StopContext] = {}
        for position in state.open_positions:
            lot = self._lots[position.instrument_id]
            last = self._last_prices.get(position.instrument_id)
            if last is None:
                # Nothing has ever printed for a holding we think we have.
                # Refusing to decide is right: the engine does the same, and
                # guessing a price here would move a stop on an invention.
                self._decision = SessionDecision(
                    session_date=session_date,
                    considered=0,
                    entered=0,
                    exits=0,
                    declined=(),
                    undecided=(
                        f"no price has ever printed for held instrument "
                        f"{position.instrument_id}, so no stop could be managed"
                    ),
                )
                return 0
            contexts[position.instrument_id] = StopContext(
                last_price=last,
                high_since_entry=lot.highest,
                sessions_held=lot.sessions_held,
                partial_profit_taken=lot.partial_profit_taken,
                atr=self.atr.atr(position.instrument_id),
                low_since_entry=lot.lowest,
            )

        # **Held names are candidates too**, as they are in the backtester
        # (`engine._decide`). Until 2026-12-13 they were dropped here, so the
        # paper book could never add to a holding -- the armed `PyramidRule`
        # never saw an add to judge -- and never re-bought a name the same
        # session sold, which the Retirement books do every rebalance a name
        # is picked again. Found by running a Retirement book both ways:
        # 224 of 228 entries agreed and the rest were all this.
        eligible = [candidate for candidate in candidates if candidate.instrument_id in bars]
        plan = self.cycle.plan(state, eligible, contexts)

        exiting = {signal.instrument_id: str(signal.reason) for signal in plan.exits}
        positions = {p.instrument_id: p for p in state.open_positions}
        stops: list[StopReading] = []
        for update in plan.stop_updates:
            held = self._lots.get(update.instrument_id)
            if held is not None and held.tighter(update.stop_price):
                held.current_stop = update.stop_price
            if held is None:
                continue
            context = contexts[update.instrument_id]
            long = held.side is Side.LONG
            stops.append(
                StopReading(
                    instrument_id=update.instrument_id,
                    side=str(held.side),
                    last_price=context.last_price,
                    extreme=context.high_since_entry if long else context.low_since_entry,
                    atr=context.atr,
                    r_multiple=self.cycle.ladder.r_multiple(
                        positions[update.instrument_id], context.last_price
                    ),
                    entry_price=held.entry_price,
                    initial_stop=held.initial_stop,
                    stop_before=update.previous_stop,
                    stop_after=held.current_stop,
                    rung=stop_rung(
                        held.side, held.entry_price, held.initial_stop, held.current_stop
                    ),
                    note=update.reason,
                    sessions_held=held.sessions_held,
                    exit_reason=exiting.get(update.instrument_id),
                )
            )

        scores = {c.instrument_id: c for c in eligible}
        declined: list[Declined] = [
            Declined(
                instrument_id=refusal.instrument_id,
                stage="ranker",
                reasons=tuple(refusal.reasons),
                score=(
                    scores[refusal.instrument_id].score.total
                    if refusal.instrument_id in scores
                    else 0.0
                ),
                entry_price=(
                    scores[refusal.instrument_id].entry_price
                    if refusal.instrument_id in scores
                    else None
                ),
                stop_price=(
                    scores[refusal.instrument_id].stop_price
                    if refusal.instrument_id in scores
                    else None
                ),
                detail=refusal.describe(),
            )
            for refusal in plan.refusals
        ]
        for entry in plan.declined:
            blocking = tuple(a.rule_name for a in entry.verdict.assessments if a.blocks)
            # **The sizer is not a risk rule**, though the engine reports it as
            # one: `MostRestrictiveEngine` wraps a sizer refusal in a synthetic
            # REJECT named `sizer` so a verdict always names what bound it.
            # Measured 2026-11-28 on a 195-name book over 2012-2014, 40 of 82
            # refusals were the sizer -- a size under the $500 minimum, or no
            # heat budget left -- and labelling them "risk" would put them in
            # the same bucket as a breached position or sector limit, which has
            # a different remedy.
            rules = tuple(name for name in blocking if name != SIZER_RULE_NAME)
            by_risk = entry.verdict.decision is RiskDecision.REJECT and bool(rules)
            declined.append(
                Declined(
                    instrument_id=entry.candidate.instrument_id,
                    stage="risk" if by_risk else "sizing",
                    reasons=rules if by_risk else (entry.sizing.binding_constraint,),
                    score=entry.candidate.score.total,
                    entry_price=entry.candidate.entry_price,
                    stop_price=entry.candidate.stop_price,
                    detail=entry.explain(),
                )
            )

        placed = 0
        exits = 0
        acted: list[Acted] = []
        for signal in plan.exits:
            holding = self._lots.get(signal.instrument_id)
            if holding is None or signal.instrument_id not in bars:
                continue
            if holding.quantity <= 0 or signal.fraction <= 0:
                continue
            # The backtester's rule, shared (`exit_quantity`): rounding down
            # here sold 72 shares where every published result sold 73.
            # **Whole shares, except to close a fractional holding whole**: a
            # split can leave one fractional (163 x 1.5 = 244.5). The
            # backtester then sells 244.5, and so does this -- the venue takes
            # a fractional order only when it closes the holding exactly, as a
            # broker pays out a fraction. Any other fraction is floored, since
            # the venue would refuse it.
            quantity = exit_quantity(holding.quantity, signal.fraction)
            if quantity != holding.quantity:
                quantity = quantity.to_integral_value(rounding="ROUND_DOWN")
            if quantity <= 0:
                continue
            sent = self._submit(
                session_date,
                signal.instrument_id,
                holding.closing_side,
                quantity,
                intent=f"exit: {signal.reason}",
            )
            placed += sent
            exits += sent
            if sent and signal.reason is ExitReason.PARTIAL_PROFIT:
                # **Taken once, as the ladder's rule says.** Until 2026-12-02
                # nothing here set this flag -- the backtester did
                # (`engine._exit_order`) and this loop read it, persisted it and
                # resumed it, but never wrote it -- so a position holding at or
                # above the trigger would have sold another third every session.
                # It had not fired in any paper book when found. Set when the
                # order is sent, as the backtester does, so both paths take the
                # same decision.
                holding.partial_profit_taken = True
            if sent:
                acted.append(
                    Acted(
                        instrument_id=signal.instrument_id,
                        side=str(holding.closing_side),
                        quantity=quantity,
                        reason=str(signal.reason),
                        detail=signal.detail,
                    )
                )
        entered = 0
        for entry in plan.entries:
            if entry.quantity <= 0:
                continue
            whole = entry.quantity.to_integral_value(rounding="ROUND_DOWN")
            if whole <= 0:
                # Accepted by sizing and risk, and still not placed: a size
                # under one share. Silent until 2026-11-28; it is a refusal
                # like any other and is recorded as one.
                declined.append(
                    Declined(
                        instrument_id=entry.candidate.instrument_id,
                        stage="rounding",
                        reasons=("under_one_share",),
                        score=entry.candidate.score.total,
                        entry_price=entry.candidate.entry_price,
                        stop_price=entry.candidate.stop_price,
                        detail=f"sized at {entry.quantity} shares, which rounds down to none",
                    )
                )
                continue
            short = entry_side(entry.candidate.score.direction) is Side.SHORT
            opening = OrderSide.SELL_SHORT if short else OrderSide.BUY
            sent = self._submit(
                session_date,
                entry.candidate.instrument_id,
                opening,
                whole,
                candidate=entry.candidate,
                intent=(
                    "entry: the rule signalled a short and risk and sizing accepted it"
                    if short
                    else "entry: the rule signalled and risk and sizing accepted it"
                ),
            )
            placed += sent
            entered += sent
            if sent:
                acted.append(
                    Acted(
                        instrument_id=entry.candidate.instrument_id,
                        side=str(opening),
                        quantity=whole,
                        reason="entry_signal",
                        detail=entry.explain(),
                        score=entry.candidate.score.total,
                        entry_price=entry.candidate.entry_price,
                        stop_price=entry.candidate.stop_price,
                        binding_constraint=entry.sizing.binding_constraint,
                    )
                )
        self._decision = SessionDecision(
            session_date=session_date,
            considered=len(eligible),
            entered=entered,
            exits=exits,
            declined=tuple(declined),
            acted=tuple(acted),
            stops=tuple(stops),
        )
        return placed

    def last_decision(self) -> SessionDecision | None:
        """The latest session's decision pass, including what it turned down."""
        return self._decision

    def _submit(
        self,
        session_date: dt.date,
        instrument_id: int,
        side: OrderSide,
        quantity: Decimal,
        candidate: EntryCandidate | None = None,
        intent: str | None = None,
    ) -> int:
        if quantity <= 0:
            return 0
        prefix = "e" if side in (OrderSide.BUY, OrderSide.SELL_SHORT) else "x"
        order = OrderRequest(
            client_order_id=f"{prefix}-{instrument_id}-{session_date.isoformat()}",
            portfolio_id=self.portfolio_id,
            instrument_id=instrument_id,
            side=side,
            order_type=OrderType.MARKET,
            quantity=quantity,
            # The reason, on the order itself, so the order row answers "why"
            # without the journal. Before 2026-11-29 this was the prefix alone.
            intent=(intent or f"{prefix} from live-shaped session")[:128],
        )
        self.service.place(order)
        self._orders += 1
        if candidate is not None:
            # The intended stop is remembered against the decision, not the
            # fill, because the fill price is not known yet and the stop was
            # part of the decision.
            self._pending_stops[instrument_id] = candidate.stop_price
        return 1

    def _apply_fill(self, fill: Fill, session_date: dt.date) -> None:
        lot = self._lots.get(fill.instrument_id)
        if fill.side in (OrderSide.BUY, OrderSide.SELL_SHORT):
            side = Side.LONG if fill.side is OrderSide.BUY else Side.SHORT
            sign = 1 if side is Side.LONG else -1
            if lot is not None and lot.side is not side:
                # The venue fills nothing that would net a held position, so
                # this is a fill we cannot have asked for. Raised, not merged:
                # merging would invent a holding neither book holds.
                raise ValueError(
                    f"a {fill.side} fill for instrument {fill.instrument_id}, which is held "
                    f"{lot.side}; the venue should have filled nothing"
                )
            if lot is None:
                # **Popped, not read.** A stop belongs to one decision. Leaving
                # it here would hand it to the next entry in the same
                # instrument, months later, at a price it has nothing to do
                # with -- see `_pending_stops`.
                intended = self._pending_stops.pop(fill.instrument_id, None)
                # The configured distance, on the side the stop belongs:
                # below a long's fill, above a short's.
                fallback = fill.price * (1 + sign * (self._fallback_stop - 1))
                stop = intended if intended is not None else fallback
                if sign * (fill.price - stop) <= 0:
                    # **The backtester's option does not exist here.** When a
                    # fill gaps through the intended stop, `engine._settle`
                    # declines to open the position at all and counts it in
                    # `abandoned_entries` -- the premise "enter here, risk down
                    # to there" no longer holds.
                    #
                    # In live the shares are already bought. There is nothing to
                    # decline: refusing to record the lot would leave us holding
                    # a position our own model does not know about, which is the
                    # precise drift reconciliation exists to catch, caused by us.
                    #
                    # So the fill is accepted and the stop is placed the
                    # configured distance below it, which keeps R defined. The
                    # alternative -- exiting immediately -- is trading logic and
                    # needs a scoped proposition, so it is not taken here.
                    self.premise_failed += 1
                    stop = fallback
                self._lots[fill.instrument_id] = Lot(
                    instrument_id=fill.instrument_id,
                    quantity=fill.quantity,
                    entry_price=fill.price,
                    initial_stop=stop,
                    current_stop=stop,
                    highest=fill.price,
                    opened_on=session_date,
                    side=side,
                    lowest=fill.price if side is Side.SHORT else None,
                )
            else:
                # An add to a holding keeps the holding's stop, as the
                # backtester's `open_lot` does, so the add's intended stop is
                # discarded here -- left behind, it would be handed to the next
                # fresh entry in this instrument (see the pop above).
                self._pending_stops.pop(fill.instrument_id, None)
                total = lot.quantity + fill.quantity
                lot.entry_price = (
                    lot.entry_price * lot.quantity + fill.price * fill.quantity
                ) / total
                lot.quantity = total
        elif lot is not None:
            lot.quantity -= fill.quantity
            if lot.quantity <= 0:
                self._lots.pop(fill.instrument_id, None)
        self._cash += fill.net_value

    def _apply_splits(self, ratios: Mapping[int, Decimal]) -> None:
        for instrument_id, ratio in ratios.items():
            if ratio <= 0:
                continue
            lot = self._lots.get(instrument_id)
            if lot is not None:
                lot.quantity *= ratio
                lot.entry_price /= ratio
                lot.initial_stop /= ratio
                lot.current_stop /= ratio
                lot.highest /= ratio
                # A short's extreme, restated as the backtester restates it.
                # Missing until 2026-12-05; no short had been held across a split.
                if lot.lowest is not None:
                    lot.lowest /= ratio
            if instrument_id in self._last_prices:
                self._last_prices[instrument_id] /= ratio
