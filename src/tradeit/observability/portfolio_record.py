"""Writers for the four portfolio tables that had none, and the reader that pays for them.

**`portfolios`, `positions`, `portfolio_snapshots` and `risk_snapshots` were
declared in `storage/tables.py` and constructed nowhere in `src/tradeit`.**
Every run hardcoded ``portfolio_id=1`` pointing at a row that did not exist, so
every `orders` and `executions` row in all three decision records carries a
dangling foreign key. Measured 2026-11-19.

That absence is the root of three separate things, which is why it is worth
closing rather than working around:

* **`tradeit plan` read its holdings from a JSON file the operator edits**,
  because there was nowhere else to read them from
  ([ADR-0039](../../../docs/adr/0039-a-refusal-must-name-the-limit-that-caused-it.md)).
  Since 2026-11-26 it can read them from a book recorded here instead
  (`tradeit.decide.book`).
* **A paper session cannot resume.** `LiveShapedSession.__post_init__` sets cash
  to `initial_capital` and lots to empty, and no loader exists — so Phase 11's
  closure is real for *equivalence* (1,457 of 1,457 fills agreed) and not for
  *operation*: every session starts flat, in memory, and nothing rebuilds it
  tomorrow.
* **The governed research loop Phase 12 still owes** needs a portfolio whose
  state survives the process that produced it.

**The reader is the point, not the writers.** Four `session.add` calls are
trivial; what they are *for* is :func:`load_portfolio_state`, which rebuilds a
:class:`PortfolioState` from the rows so the next session continues from the
last one instead of starting over.

Two rules this module keeps
---------------------------

**A position without a stop is not written.** `PositionState` says a position
without one "has undefined risk, cannot be sized, cannot be aggregated into
portfolio heat, and is therefore not a position this system will hold", and the
column is nullable only because a *closed* position no longer needs one. Writing
an open position with a null stop would put a row in the database that the
domain refuses to construct.

**A snapshot is a fact about a session, not a running total.** `session_date`
plus `portfolio_id` identifies one, and writing a second for the same pair is a
contradiction rather than an update — so it raises instead of silently making
the later row win.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.core.enums import (
    OrderSide,
    OrderStatus,
    OrderType,
    PositionStatus,
    Side,
    TimeInForce,
    TradingMode,
)
from tradeit.execution.base import Fill, OrderRequest

# **Downhill, and deliberately this way round.** `observability` already
# imports `execution` (`base.py` takes `Fill`, `record.py` takes the journal)
# and nothing in `execution` imports `observability` -- the rule that keeps
# SQLAlchemy out of the backtest engine's import graph. `LadderState` is
# imported rather than re-declared so the thing written and the thing resumed
# cannot drift apart.
from tradeit.execution.journal import JournalEntryKind, record_entry
from tradeit.execution.live_shape import LadderState, SessionDecision
from tradeit.execution.paper import PaperOrderStatus
from tradeit.observability.record import record_execution, record_order
from tradeit.portfolio.base import PortfolioState, PositionState
from tradeit.risk.base import RiskSnapshot as RiskSnapshotValue
from tradeit.storage.tables import (
    Execution,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RiskSnapshot,
    StopObservation,
)
from tradeit.storage.tables import RuleObservation as RuleObservationRow

if TYPE_CHECKING:
    from tradeit.opportunity.screen import RuleObservation

__all__ = [
    "DecisionRecord",
    "OrderSync",
    "PositionSync",
    "RecordedOrder",
    "SnapshotExists",
    "last_recorded_session",
    "load_ladder_state",
    "load_open_orders",
    "load_portfolio_state",
    "portfolio_named",
    "record_borrow",
    "record_decision",
    "record_portfolio",
    "record_portfolio_snapshot",
    "record_position",
    "record_risk_snapshot",
    "record_rule_observations",
    "recorded_peak_equity",
    "sync_executions",
    "sync_orders",
    "sync_positions",
]


class SnapshotExists(ValueError):
    """A second snapshot for one portfolio and session, which is a contradiction."""


def record_portfolio(
    session: Session,
    *,
    name: str,
    mode: TradingMode,
    initial_capital: Decimal,
    inception_date: dt.date,
    base_currency: str = "USD",
    strategy_id: int | None = None,
    broker_account_ref: str | None = None,
) -> Portfolio:
    """Create the row every other table has been pointing at.

    ``mode`` is required and has no default. A portfolio that does not say
    whether it is backtest, paper or live is the one ambiguity this system can
    least afford, and :class:`TradingMode` is the enum the interlock reads.
    """
    if initial_capital <= 0:
        raise ValueError(f"initial capital must be positive, got {initial_capital}")
    row = Portfolio(
        name=name,
        mode=str(mode),
        strategy_id=strategy_id,
        base_currency=base_currency,
        initial_capital=initial_capital,
        inception_date=inception_date,
        broker_account_ref=broker_account_ref,
        is_active=True,
    )
    session.add(row)
    session.flush()
    return row


def record_position(
    session: Session,
    position: PositionState,
    *,
    highest_since_entry: Decimal | None = None,
    sessions_held: int | None = None,
    partial_profit_taken: bool | None = None,
    lowest_since_entry: Decimal | None = None,
) -> Position:
    """Persist one position exactly as the domain holds it.

    Takes the :class:`PositionState` rather than loose fields so the row cannot
    disagree with the object the cycle actually decided on — the same reason
    :func:`~tradeit.observability.record.record_order` takes an
    :class:`OrderRequest`.

    **The three ladder fields are separate arguments, and default to None.**
    They are not on ``PositionState`` because that value is shared with the
    backtester and the risk layer and must not grow execution-only fields; they
    live on ``execution.live_shape.Lot``, whose docstring says losing them
    "would reset the stop ladder on every restart". A ``None`` means *nobody
    recorded this*, and `LiveShapedSession` refuses to resume such a position
    rather than resuming it from a default — see migration
    ``0022_position_ladder_state``.
    """
    if position.status is PositionStatus.OPEN and position.stop_price is None:
        raise ValueError(
            f"open position on instrument {position.instrument_id} has no stop; "
            "a position without one has undefined risk and cannot be aggregated "
            "into portfolio heat, so it is not written"
        )
    row = Position(
        portfolio_id=position.portfolio_id,
        instrument_id=position.instrument_id,
        side=str(position.side),
        status=str(position.status),
        quantity=position.quantity,
        average_entry_price=position.average_entry_price,
        stop_price=position.stop_price,
        initial_stop_price=position.initial_stop_price,
        target_price=position.target_price,
        opened_on=position.opened_on,
        closed_on=position.closed_on,
        realised_pnl=position.realised_pnl,
        pyramid_entries=position.pyramid_entries,
        highest_since_entry=highest_since_entry,
        sessions_held=sessions_held,
        partial_profit_taken=partial_profit_taken,
    )
    if lowest_since_entry is not None:
        # Named only for a short, so writing a long never touches the column
        # (deferred on the ORM: see ``Position.lowest_since_entry``).
        row.lowest_since_entry = lowest_since_entry
    session.add(row)
    return row


def _refuse_duplicate(session: Session, table: type, portfolio_id: int, day: dt.date) -> None:
    existing = session.execute(
        select(table.id).where(  # type: ignore[attr-defined]
            table.portfolio_id == portfolio_id,  # type: ignore[attr-defined]
            table.session_date == day,  # type: ignore[attr-defined]
        )
    ).first()
    if existing is not None:
        raise SnapshotExists(
            f"{table.__tablename__} already holds portfolio {portfolio_id} for {day}; "  # type: ignore[attr-defined]
            "a second row for one session is a contradiction, not an update"
        )


def record_portfolio_snapshot(
    session: Session,
    state: PortfolioState,
    *,
    session_date: dt.date,
    peak_equity: Decimal | None = None,
    realised_pnl_to_date: Decimal = Decimal(0),
) -> PortfolioSnapshot:
    """What the portfolio was worth at the close of one session.

    ``CyclePlan.projected`` is exactly this shape, which is why this is the
    cheapest of the four writers to make honest: the cycle already reports "the
    portfolio as it would stand" rather than leaving the caller to reconstruct
    it and get subtly wrong.

    ``drawdown_pct`` is derived here rather than stored by the caller, so it
    cannot disagree with the equity and peak beside it. With no peak supplied it
    is **null, not zero** — unknown drawdown and no drawdown are different
    facts.
    """
    _refuse_duplicate(session, PortfolioSnapshot, state.portfolio_id, session_date)
    long_value = sum(
        (
            position.market_value(
                state.last_prices.get(position.instrument_id, position.average_entry_price)
            )
            for position in state.open_positions
            if position.side is Side.LONG
        ),
        Decimal(0),
    )
    short_value = sum(
        (
            position.market_value(
                state.last_prices.get(position.instrument_id, position.average_entry_price)
            )
            for position in state.open_positions
            if position.side is not Side.LONG
        ),
        Decimal(0),
    )
    drawdown = None
    if peak_equity is not None and peak_equity > 0:
        drawdown = float(max((peak_equity - state.equity) / peak_equity, Decimal(0)))
    row = PortfolioSnapshot(
        portfolio_id=state.portfolio_id,
        session_date=session_date,
        as_of=state.as_of,
        cash=state.cash,
        equity=state.equity,
        long_market_value=long_value,
        short_market_value=short_value,
        position_count=state.position_count,
        realised_pnl_to_date=realised_pnl_to_date,
        # Equity less cash less what was put in is not derivable from a single
        # snapshot, so the unrealised figure is the marked value against cost,
        # on each position's own side: a short gains as its price falls.
        # `short_market_value` above is what the shorts would cost to buy back,
        # a positive figure, as `long_market_value` is what the longs would
        # fetch.
        unrealised_pnl=sum(
            (
                position.unrealised_pnl(
                    state.last_prices.get(position.instrument_id, position.average_entry_price)
                )
                for position in state.open_positions
            ),
            Decimal(0),
        ),
        peak_equity=peak_equity,
        drawdown_pct=drawdown,
    )
    session.add(row)
    return row


def record_risk_snapshot(session: Session, snapshot: RiskSnapshotValue) -> RiskSnapshot:
    """Persist what `risk.snapshot.build_snapshot` already computes.

    The domain value and this table have carried the same fields since Phase 8
    and nothing connected them, so `build_snapshot`'s only caller was a script
    that printed the result and dropped it.
    """
    _refuse_duplicate(session, RiskSnapshot, snapshot.portfolio_id, snapshot.session_date)
    row = RiskSnapshot(
        portfolio_id=snapshot.portfolio_id,
        session_date=snapshot.session_date,
        as_of=snapshot.as_of,
        equity=snapshot.equity,
        open_risk=snapshot.open_risk,
        heat_pct=snapshot.heat,
        position_count=snapshot.position_count,
        largest_position_pct=snapshot.largest_position_pct,
        gross_exposure_pct=snapshot.gross_exposure_pct,
        max_pairwise_correlation=snapshot.max_pairwise_correlation,
        drawdown_from_peak_pct=snapshot.drawdown_from_peak,
        sector_exposures=dict(snapshot.sector_exposures),
        # Stored as a list rather than a count: "which limits" and "how many"
        # are different questions and only the first is actionable.
        limit_breaches=list(snapshot.limit_breaches),
        strategy_config_digest=snapshot.strategy_config_digest,
    )
    session.add(row)
    return row


def load_portfolio_state(
    session: Session,
    portfolio_id: int,
    *,
    as_of: dt.datetime,
    last_prices: dict[int, Decimal] | None = None,
) -> PortfolioState | None:
    """Rebuild a portfolio from its rows, so the next session continues the last.

    **This is what the writers above are for.** Returns ``None`` when the
    portfolio has no snapshot — which is a different answer from an empty
    portfolio, and the caller must not conflate them: "we have never recorded
    this portfolio" and "this portfolio holds nothing" lead to opposite
    decisions, and the second is a legitimate state to resume from.

    Cash and equity come from the **most recent snapshot at or before**
    ``as_of``; positions are the rows still open. Equity is taken as recorded
    rather than recomputed from `last_prices`, because a snapshot is a fact
    about the session that produced it and recomputing it here would silently
    re-mark a closed book at today's prices.
    """
    snapshot = session.execute(
        select(PortfolioSnapshot)
        .where(
            PortfolioSnapshot.portfolio_id == portfolio_id,
            PortfolioSnapshot.as_of <= as_of,
        )
        .order_by(PortfolioSnapshot.as_of.desc())
        .limit(1)
    ).scalar_one_or_none()
    if snapshot is None:
        return None

    rows = session.execute(
        select(Position).where(
            Position.portfolio_id == portfolio_id,
            Position.status == str(PositionStatus.OPEN),
        )
    ).scalars()
    positions = tuple(
        PositionState(
            position_id=int(row.id),
            portfolio_id=int(row.portfolio_id),
            instrument_id=int(row.instrument_id),
            side=Side(row.side),
            status=PositionStatus(row.status),
            quantity=row.quantity,
            average_entry_price=row.average_entry_price,
            stop_price=row.stop_price,
            opened_on=row.opened_on,
            closed_on=row.closed_on,
            realised_pnl=row.realised_pnl,
            initial_stop_price=row.initial_stop_price,
            target_price=row.target_price,
            pyramid_entries=row.pyramid_entries,
        )
        for row in rows
    )
    return PortfolioState(
        portfolio_id=portfolio_id,
        as_of=snapshot.as_of,
        cash=snapshot.cash,
        equity=snapshot.equity,
        positions=positions,
        last_prices=dict(last_prices or {}),
        # The peak survives the restart with the book, so a drawdown measured
        # after it is measured from the real high rather than from today.
        # Bounded by the same ``as_of``: a book read as of an earlier date must
        # not see a high it had not reached yet.
        peak_equity=recorded_peak_equity(session, portfolio_id, as_of=as_of),
    )


# -- the book, kept current rather than logged ------------------------------


@dataclass(frozen=True, slots=True)
class PositionSync:
    """What one session's write did to the book."""

    opened: int
    updated: int
    closed: int

    def describe(self) -> str:
        return f"{self.opened} opened, {self.updated} updated, {self.closed} closed"


def sync_positions(
    session: Session,
    portfolio_id: int,
    positions: Sequence[PositionState],
    ladder: Mapping[int, LadderState],
    *,
    closed_on: dt.date,
) -> PositionSync:
    """Make ``positions`` describe the book as it now stands.

    **`positions` is the running total, not a log.** The table's own docstring
    says so -- "the immutable record is `executions`; this table is the running
    total" -- so one holding gets one row for its lifetime, updated in place,
    and a holding that has gone is *closed* rather than deleted.
    :func:`record_position` inserts unconditionally and is the right primitive
    for a first write; this is the one a session loop needs, because calling
    the other every session would write a new open row per session and the
    reader would restore the same holding several times over.

    **A holding whose ladder state is missing is refused, not written.**
    `LiveShapedSession._adopt` refuses to resume such a position -- correctly,
    because a trailing stop resumed from a reset high is looser than the one in
    force. Writing it incomplete here would move that failure to tomorrow,
    where it is a crash in a session that was meant to continue rather than an
    error in the session that caused it.

    ``initial_stop_price`` is written on the insert and never on an update. It
    is the premise the entry was decided on and defines R; a later write that
    could move it would make the recorded risk of a trade depend on when it was
    last saved.
    """
    rows = {
        int(row.instrument_id): row
        for row in session.execute(
            select(Position).where(
                Position.portfolio_id == portfolio_id,
                Position.status == str(PositionStatus.OPEN),
            )
        ).scalars()
    }
    opened = updated = closed_again = 0
    for position in positions:
        if position.status is not PositionStatus.OPEN:
            continue
        state = ladder.get(position.instrument_id)
        if state is None:
            raise ValueError(
                f"refusing to write instrument {position.instrument_id} with no ladder "
                "state: the high since entry, sessions held and partial-profit flag are "
                "ours and cannot be recovered from a broker, so a row without them is "
                "one that cannot be resumed"
            )
        row = rows.pop(position.instrument_id, None)
        if row is not None and row.opened_on != position.opened_on:
            # **A different holding of the same security**: sold and bought
            # back within one session, as a Retirement book does when a
            # rebalance picks a name whose 63 sessions are up. Updating the
            # old row would carry its initial stop -- the R the new trade is
            # measured in -- and its entry date into the new one. Closed, and
            # the new holding gets its own row.
            row.status = str(PositionStatus.CLOSED)
            row.closed_on = closed_on
            closed_again += 1
            row = None
        if row is None:
            record_position(
                session,
                position,
                highest_since_entry=state.highest,
                sessions_held=state.sessions_held,
                partial_profit_taken=state.partial_profit_taken,
                lowest_since_entry=state.lowest,
            )
            opened += 1
            continue
        row.quantity = position.quantity
        row.average_entry_price = position.average_entry_price
        row.stop_price = position.stop_price
        row.target_price = position.target_price
        row.realised_pnl = position.realised_pnl
        row.pyramid_entries = position.pyramid_entries
        row.highest_since_entry = state.highest
        row.sessions_held = state.sessions_held
        row.partial_profit_taken = state.partial_profit_taken
        if state.lowest is not None:
            row.lowest_since_entry = state.lowest
        updated += 1

    for row in rows.values():
        # Closed, not deleted, and the quantity is left as it was: what the
        # position held is a fact about it, and the realised P&L belongs to
        # `executions`, which this writer does not read.
        row.status = str(PositionStatus.CLOSED)
        row.closed_on = closed_on
    session.flush()
    return PositionSync(opened=opened, updated=updated, closed=len(rows) + closed_again)


# -- what resume needs to ask the record ------------------------------------


def portfolio_named(session: Session, name: str) -> Portfolio | None:
    """The portfolio to continue, or ``None`` to create one.

    Looked up by name because that is what an operator has: a run is resumed
    by saying which portfolio it is, not by remembering a row id.
    """
    return session.execute(select(Portfolio).where(Portfolio.name == name)).scalar_one_or_none()


def last_recorded_session(session: Session, portfolio_id: int) -> dt.date | None:
    """The last session this portfolio has a snapshot for.

    A resumed run must start *after* it. Re-running a recorded session would
    hit :class:`SnapshotExists`, which is the right refusal and the wrong place
    to discover the mistake -- the caller can skip the sessions already done.
    """
    return session.execute(
        select(func.max(PortfolioSnapshot.session_date)).where(
            PortfolioSnapshot.portfolio_id == portfolio_id
        )
    ).scalar_one_or_none()


def recorded_peak_equity(
    session: Session, portfolio_id: int, *, as_of: dt.datetime | None = None
) -> Decimal | None:
    """The highest equity this portfolio has ever been recorded at.

    Derived from the record rather than held in memory, so it survives a
    restart. A peak that reset on every restart would make every recorded
    drawdown an understatement -- and understating drawdown is the direction
    that gets a strategy promoted.

    Takes the larger of each snapshot's ``equity`` and its own ``peak_equity``,
    because the first snapshot of a run has no prior peak to carry and is
    itself the peak so far.
    """
    query = select(
        func.max(PortfolioSnapshot.equity), func.max(PortfolioSnapshot.peak_equity)
    ).where(PortfolioSnapshot.portfolio_id == portfolio_id)
    if as_of is not None:
        query = query.where(PortfolioSnapshot.as_of <= as_of)
    equity, peak = session.execute(query).one()
    candidates = [value for value in (equity, peak) if value is not None]
    return max(candidates) if candidates else None


def load_ladder_state(session: Session, portfolio_id: int) -> dict[int, LadderState]:
    """The three fields a broker cannot report, for the positions still open.

    **A position missing any of them is left out rather than defaulted**, so
    `LiveShapedSession` refuses it by name instead of silently resuming a
    reset ladder. Rows written before migration ``0022_position_ladder_state``
    have all three null, and that is the case this absence is for.
    """
    rows = session.execute(
        select(
            Position.instrument_id,
            Position.highest_since_entry,
            Position.sessions_held,
            Position.partial_profit_taken,
            Position.side,
        ).where(
            Position.portfolio_id == portfolio_id,
            Position.status == str(PositionStatus.OPEN),
        )
    ).all()
    # A short's low, asked for only when a short is open, so a book made before
    # the column existed -- which holds no short -- is never asked for it.
    shorts = [int(row[0]) for row in rows if row[4] == str(Side.SHORT)]
    lows: dict[int, Decimal | None] = {}
    if shorts:
        lows = {
            int(instrument_id): low
            for instrument_id, low in session.execute(
                select(Position.instrument_id, Position.lowest_since_entry).where(
                    Position.portfolio_id == portfolio_id,
                    Position.status == str(PositionStatus.OPEN),
                    Position.instrument_id.in_(shorts),
                )
            ).all()
        }
    return {
        int(instrument_id): LadderState(
            highest=highest,
            sessions_held=int(held),
            partial_profit_taken=bool(taken),
            lowest=lows.get(int(instrument_id)),
        )
        for instrument_id, highest, held, taken, side in rows
        if highest is not None
        and held is not None
        and taken is not None
        # A short without its low is left out, as a long without its high is.
        and (side != str(Side.SHORT) or lows.get(int(instrument_id)) is not None)
    }


# -- orders in flight, which a restart must not drop -------------------------

#: The statuses an order can still fill from.
_RESTING = (str(OrderStatus.NEW), str(OrderStatus.PARTIALLY_FILLED))
_TERMINAL = (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.EXPIRED, OrderStatus.REJECTED)


@dataclass(frozen=True, slots=True)
class OrderSync:
    """What one session's write did to the order record."""

    inserted: int
    updated: int


@dataclass(frozen=True, slots=True)
class RecordedOrder:
    """An order the record says is still resting at the venue."""

    request: OrderRequest
    broker_order_id: str
    #: The session the order was decided on, whose bar set its fill price.
    decided_on: dt.date
    #: The protective stop for an entry; None for an exit.
    intended_stop: Decimal | None


def sync_orders(
    session: Session,
    portfolio_id: int,
    history: Sequence[tuple[OrderRequest, PaperOrderStatus]],
    intended_stops: Mapping[int, Decimal],
    *,
    decided_at: dt.datetime,
) -> OrderSync:
    """Write the venue's orders down, so the ones still resting survive a restart.

    **Found 2026-11-26** (`docs/PLAN_FROM_BOOK_2026-11-26.md`): with positions
    recorded and orders not, a book run one process per session placed 379
    orders over 144 sessions and filled none. Every order decided at a close
    fills at the next session's bars, so every one was in flight when its
    process ended, and dropped.

    Keyed on ``client_order_id``, the column's unique key: an order not yet
    written was placed this session and is inserted with ``decided_at``; one
    already written has its status brought up to date. An order restored
    after a restart comes back with the same client id, so it updates its row
    rather than duplicating it.

    ``intended_stops`` is read **only on insert, and only for a buy** -- the
    stop an entry was decided with, which the venue never sees and the driver
    pops when the entry fills. An entry with none recorded is refused, for the
    same reason a position without its ladder is: resumed, it would fill with
    a stop decided for no trade.
    """
    rows = {
        row.client_order_id: row
        for row in session.execute(select(Order).where(Order.portfolio_id == portfolio_id))
        .scalars()
        .all()
    }
    inserted = updated = 0
    for request, status in history:
        row = rows.get(request.client_order_id)
        completed = status.updated_at if status.status in _TERMINAL else None
        if row is None:
            intended = None
            if request.is_entry:
                intended = intended_stops.get(request.instrument_id)
                if intended is None:
                    raise ValueError(
                        f"refusing to write entry {request.client_order_id} with no "
                        "intended stop: resumed, it would fill with a stop decided for "
                        "no trade, and the initial stop defines R"
                    )
            # Through `record_order`, the one writer `orders` has: a second
            # constructor here would be a second definition of what a row is.
            row = record_order(
                session,
                request,
                submitted_at=decided_at,
                status=status.status,
                broker_order_id=status.broker_order_id,
                intended_stop_price=intended,
            )
            row.filled_quantity = status.filled_quantity
            row.completed_at = completed
            inserted += 1
            continue
        if row.status != str(status.status) or row.filled_quantity != status.filled_quantity:
            row.status = str(status.status)
            row.filled_quantity = status.filled_quantity
            row.completed_at = completed
            updated += 1
    session.flush()
    return OrderSync(inserted=inserted, updated=updated)


def sync_executions(
    session: Session,
    portfolio_id: int,
    fills: Sequence[Fill],
    *,
    account_id: str,
    session_date: dt.date,
) -> int:
    """Write each fill down against the order it filled. Returns how many were new.

    **Found 2026-11-28.** The book recorded orders, positions and equity, and
    no fill: every closed position carried ``realised_pnl`` 0 and no exit
    price, so nothing on disk could say what a trade made. The venue had the
    price all along; it was dropped at the end of each session.

    A paper fill names its order by the venue's sequence number, and the venue
    issues broker ids as ``<account>-<sequence:06d>`` (`PaperBroker`), which is
    the key `orders.broker_order_id` is written with -- so the fill finds its
    row without guessing.

    **Idempotent.** A session re-run after a restart replays its fills; each is
    keyed ``<broker id>@<session>``, and the venue fills an order at most once
    per session, so a replayed fill is recognised and skipped rather than
    counted twice.

    A fill whose order is not recorded raises: it would be money moved with no
    decision behind it, which is the one thing this record exists to rule out.
    """
    if not fills:
        return 0
    orders = {
        row.broker_order_id: row
        for row in session.execute(select(Order).where(Order.portfolio_id == portfolio_id))
        .scalars()
        .all()
    }
    seen = set(
        session.execute(
            select(Execution.broker_execution_id).where(
                Execution.portfolio_id == portfolio_id,
                Execution.session_date == session_date,
            )
        )
        .scalars()
        .all()
    )
    written = 0
    for fill in fills:
        broker_order_id = f"{account_id}-{fill.order_id:06d}"
        order = orders.get(broker_order_id)
        if order is None:
            raise ValueError(
                f"fill for {broker_order_id} on {session_date} has no recorded order; "
                "writing it would record a trade nothing decided"
            )
        key = f"{broker_order_id}@{session_date.isoformat()}"
        if key in seen:
            continue
        record_execution(
            session,
            fill,
            order_id=int(order.id),
            portfolio_id=portfolio_id,
            session_date=session_date,
            broker_execution_id=key,
        )
        seen.add(key)
        written += 1
    session.flush()
    return written


def load_open_orders(session: Session, portfolio_id: int) -> tuple[RecordedOrder, ...]:
    """The orders the record says are still resting, oldest first.

    **A partly filled order is refused, not restored.** The paper venue
    cancels a day order's remainder in the same ``advance`` that part-filled
    it, so none should ever be written resting; one that was is a record this
    reader cannot honestly continue, because the part that filled is already
    in the position and restoring the full quantity would buy it twice.
    """
    rows = (
        session.execute(
            select(Order)
            .where(Order.portfolio_id == portfolio_id, Order.status.in_(_RESTING))
            .order_by(Order.broker_order_id)
        )
        .scalars()
        .all()
    )
    out: list[RecordedOrder] = []
    for row in rows:
        if row.filled_quantity:
            raise ValueError(
                f"order {row.client_order_id} is recorded resting with {row.filled_quantity} "
                "already filled; restoring it would buy the filled part twice"
            )
        if row.broker_order_id is None or row.submitted_at is None:
            raise ValueError(
                f"order {row.client_order_id} is resting with no broker id or decision "
                "time, so it cannot be put back at the venue it came from"
            )
        out.append(
            RecordedOrder(
                request=OrderRequest(
                    client_order_id=row.client_order_id,
                    portfolio_id=int(row.portfolio_id),
                    instrument_id=int(row.instrument_id),
                    side=OrderSide(row.side),
                    order_type=OrderType(row.order_type),
                    quantity=row.quantity,
                    limit_price=row.limit_price,
                    stop_price=row.stop_price,
                    time_in_force=TimeInForce(row.time_in_force),
                    intent=row.intent or "",
                ),
                broker_order_id=str(row.broker_order_id),
                decided_on=row.submitted_at.date(),
                intended_stop=row.intended_stop_price,
            )
        )
    return tuple(out)


# -- what the session decided against ----------------------------------------

#: Who writes these rows: the paper run, not a person.
DECISION_AUTHOR = "paper-run"


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """What one session's write put in the journal."""

    declined: int
    #: Orders sent, each written as an ``entry`` or ``exit`` row with its reason.
    acted: int = 0
    #: Holdings whose stop was written to ``stop_observations``.
    stops: int = 0


def record_decision(
    session: Session, portfolio_id: int, decision: SessionDecision
) -> DecisionRecord:
    """Write one session's decision pass, and each candidate it turned down.

    **Through `record_entry`, the journal's one writer**, into
    ``journal_entries`` -- the table whose ``declined`` kind exists so "the
    refusals are evidence about the system and the journal is where they
    survive". No new table: `observability/record.py` records that a
    ``risk_verdicts`` table was proposed and rejected, and this needs nothing
    the journal lacks.

    **One ``decision`` row per session, whatever it declined.** Without it a
    session that refused nothing and a session never recorded both leave no
    row, and the screen could not say which it was looking at. Then one
    ``declined`` row per candidate, naming the stage and every reason.

    **And one ``entry`` or ``exit`` row per order sent, with its reason**
    (since 2026-11-29). The order row says what was sent; this says why, in
    the decision's own words -- which stop closed a position, which limit
    bound a size. A book written before then has orders with no such row, and
    the Ask screen says the reason was not recorded rather than inventing one.

    **And one ``stop_observations`` row per holding** (since 2026-12-06): where
    its stop stood before and after this close, and what the ladder read.
    Written here, in the decision's transaction, because it *is* part of the
    decision -- a book that recorded the exits and lost the stop moves would
    say what sold and not why the stop was there.
    """
    if decision.undecided is not None:
        summary = f"decided nothing: {decision.undecided}"
    else:
        summary = (
            f"{decision.considered} considered, {decision.entered} entered, "
            f"{decision.exits} exit(s), {len(decision.declined)} declined"
        )
    record_entry(
        session,
        kind=JournalEntryKind.DECISION,
        session_date=decision.session_date,
        portfolio_id=portfolio_id,
        summary=summary[:512],
        context={
            "considered": decision.considered,
            "entered": decision.entered,
            "exits": decision.exits,
            "declined": len(decision.declined),
            "undecided": decision.undecided,
        },
        author=DECISION_AUTHOR,
    )
    for item in decision.declined:
        record_entry(
            session,
            kind=JournalEntryKind.DECLINED,
            session_date=decision.session_date,
            portfolio_id=portfolio_id,
            instrument_id=item.instrument_id,
            summary=f"declined by {item.stage}: {', '.join(item.reasons) or 'unspecified'}"[:512],
            rationale=item.detail,
            context={
                "stage": item.stage,
                "reasons": list(item.reasons),
                "score": item.score,
                "entry_price": item.entry_price,
                "stop_price": item.stop_price,
            },
            author=DECISION_AUTHOR,
        )
    for act in decision.acted:
        side = OrderSide(act.side)
        record_entry(
            session,
            kind=JournalEntryKind.ENTRY if side in _OPENING else JournalEntryKind.EXIT,
            session_date=decision.session_date,
            portfolio_id=portfolio_id,
            instrument_id=act.instrument_id,
            summary=(f"{_DID[side]} {act.quantity} shares: {act.reason}")[:512],
            rationale=act.detail,
            context={
                "side": act.side,
                "quantity": act.quantity,
                "reason": act.reason,
                "score": act.score,
                "entry_price": act.entry_price,
                "stop_price": act.stop_price,
                "binding_constraint": act.binding_constraint,
            },
            author=DECISION_AUTHOR,
        )
    for stop in decision.stops:
        session.add(
            StopObservation(
                portfolio_id=portfolio_id,
                session_date=decision.session_date,
                instrument_id=stop.instrument_id,
                side=stop.side,
                last_price=stop.last_price,
                extreme=stop.extreme,
                atr=stop.atr,
                r_multiple=float(stop.r_multiple),
                entry_price=stop.entry_price,
                initial_stop=stop.initial_stop,
                stop_before=stop.stop_before,
                stop_after=stop.stop_after,
                rung=stop.rung,
                note=stop.note,
                sessions_held=stop.sessions_held,
                exit_reason=stop.exit_reason,
            )
        )
    return DecisionRecord(
        declined=len(decision.declined), acted=len(decision.acted), stops=len(decision.stops)
    )


def record_borrow(
    session: Session,
    portfolio_id: int,
    session_date: dt.date,
    charges: Mapping[int, Decimal],
    *,
    annual_rate: Decimal,
) -> int:
    """One journal row per short charged borrow at this close; returns the count.

    The charge is the venue's own figure, already taken from cash on both
    books; this writes it down with the rate it was charged at.
    """
    for instrument_id, fee in sorted(charges.items()):
        record_entry(
            session,
            kind=JournalEntryKind.BORROW,
            session_date=session_date,
            portfolio_id=portfolio_id,
            instrument_id=instrument_id,
            summary=f"borrow charged on a short: {fee:.2f}",
            context={"fee": fee, "annual_rate": annual_rate},
            author=DECISION_AUTHOR,
        )
    return len(charges)


#: The order sides that open a position, and what each one did, in the words a
#: journal row and the Ask screen use. A long is bought and sold; a short is
#: sold short and bought to cover (``docs/SHORT_SIDE_DESIGN.md`` §5).
_OPENING = (OrderSide.BUY, OrderSide.SELL_SHORT)
_DID = {
    OrderSide.BUY: "bought",
    OrderSide.SELL: "sold",
    OrderSide.SELL_SHORT: "sold short",
    OrderSide.BUY_TO_COVER: "bought to cover",
}


def record_rule_observations(
    session: Session, portfolio_id: int, observations: Sequence[RuleObservation]
) -> int:
    """Write what the entry rule held for each security at one close.

    **Idempotent per session**: a session that already has observations is
    left as it is and 0 is returned, so a re-run cannot double a row or
    replace what the first run saw with what a later one re-derived. All the
    observations passed must be for one session.

    Not committed here, like the rest of this module; the paper run commits
    once per session, with the decision these sit beside.
    """
    if not observations:
        return 0
    days = {o.session_date for o in observations}
    if len(days) != 1:
        raise ValueError(f"observations span {len(days)} sessions; write one session at a time")
    day = days.pop()
    already = session.execute(
        select(func.count())
        .select_from(RuleObservationRow)
        .where(
            RuleObservationRow.portfolio_id == portfolio_id,
            RuleObservationRow.session_date == day,
        )
    ).scalar_one()
    if already:
        return 0
    session.add_all(
        RuleObservationRow(
            portfolio_id=portfolio_id,
            session_date=o.session_date,
            instrument_id=o.instrument_id,
            sessions_held=o.sessions_held,
            close=o.close,
            fast_mean=o.fast_mean,
            slow_mean=o.slow_mean,
            above=o.above,
            crossed_up=o.crossed_up,
            printed=o.printed,
            volatility_60=o.volatility_60,
            excluded=o.excluded,
        )
        for o in observations
    )
    session.flush()
    return len(observations)
