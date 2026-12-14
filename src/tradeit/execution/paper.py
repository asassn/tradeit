"""A simulated venue that behaves like a venue, not like a backtester.

Phase 11's paper broker. It implements :class:`~tradeit.data.provider.BrokerProvider`
so the execution layer above cannot tell it from a live adapter -- which is the
whole reason paper results say anything about live behaviour.

What makes this different from the backtester
---------------------------------------------

The backtester owns the clock and knows every bar in advance. A broker does
not. So this class is split the way a real venue is:

* :meth:`submit_order` **accepts an order and fills nothing.** It returns
  ``NEW``, because that is what a venue says when it has taken an order and
  the market has not yet traded against it. An implementation that filled here
  would be answering with information it does not have.
* :meth:`advance` applies one session's bar to the resting orders. Everything
  that fills, fills *after* the order was placed, and the structure rather than
  a comment is what prevents a T-filled-at-T order.

**Idempotency is enforced, not documented.** ``client_order_id`` is generated
by the caller before submission, and resubmitting the same id returns the
existing order's status unchanged. Without that, a submission that times out
has no safe retry, and "did that order go through?" is answered by guessing.
Two *different* orders sharing an id is the dangerous case and raises.

**It refuses to run in live mode itself** (ADR-0004), rather than trusting its
caller. A paper adapter reachable from live configuration is a bug.

What it deliberately does not do
--------------------------------

**No margin and no partial-fill queueing across sessions.** Each is a real venue
behaviour and each would be invented here rather than modelled: maintenance
margin and queue priority are not things this project has evidence about.

**Short selling, since 2026-12-02, on the terms ``docs/SHORT_SIDE_DESIGN.md`` §5
fixes.** A short is reported as a broker reports one, a negative quantity. It is
fully collateralised -- buying power is cash less twice the shorts' value, which
is cash exactly for a book with none -- and charged borrow at
:data:`ASSUMED_BORROW_ANNUAL_RATE` on its value at each close, reported in
:attr:`PaperBroker.session_borrow` so the caller's book can charge the same.
Every name is assumed borrowable: locate and recall are not modelled, so a
paper short is an upper bound on what was tradeable.

An order that cannot fill in full against one bar fills what it can and the
remainder is **cancelled at end of session**, which is ``TimeInForce.DAY``
behaving as written. Carrying a remainder forward would be a GTC order the
caller did not ask for.

**It does not price overnight gaps against the caller's intent.** The fill model
does that, and it is the same ``BarFillModel`` the backtester uses -- so a
paper fill and a backtest fill of the same order against the same bar agree by
construction rather than by coincidence.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from tradeit.config import Settings, get_settings
from tradeit.core.enums import OrderSide, OrderStatus
from tradeit.core.models import OhlcvBar
from tradeit.execution.base import (
    ASSUMED_BORROW_ANNUAL_RATE,
    SESSIONS_PER_YEAR,
    CostModel,
    Fill,
    FillModel,
    OrderRequest,
)

__all__ = [
    "ASSUMED_BORROW_ANNUAL_RATE",
    "OrderInFlight",
    "PaperAccount",
    "PaperBroker",
    "PaperOrderStatus",
    "PaperPosition",
    "PaperTradingRefused",
]


class PaperTradingRefused(RuntimeError):
    """The paper broker was constructed where real orders could be placed."""


@dataclass(frozen=True, slots=True)
class PaperAccount:
    """Account state as this venue reports it."""

    account_id: str
    cash: Decimal
    equity: Decimal
    buying_power: Decimal
    maintenance_margin: Decimal
    as_of: dt.datetime


@dataclass(frozen=True, slots=True)
class PaperPosition:
    """A position as this venue reports it."""

    instrument_id: int | None
    symbol: str
    quantity: Decimal
    average_price: Decimal
    market_value: Decimal


@dataclass(frozen=True, slots=True)
class PaperOrderStatus:
    """Order state as this venue reports it."""

    broker_order_id: str
    client_order_id: str
    status: OrderStatus
    filled_quantity: Decimal
    average_fill_price: Decimal | None
    updated_at: dt.datetime


@dataclass(frozen=True, slots=True)
class OrderInFlight:
    """An order a previous process left resting at the venue, to be put back.

    ``reference_bar`` is the bar the order was decided on. It is carried
    because it **sets the fill price** -- see ``_Resting.reference_bar`` -- so
    an order restored without it would fill at a different price from the one
    the uninterrupted run would have paid.
    """

    request: OrderRequest
    broker_order_id: str
    reference_bar: OhlcvBar | None


@dataclass
class _Resting:
    """An accepted order and what has happened to it so far."""

    order_id: int
    broker_order_id: str
    request: OrderRequest
    status: OrderStatus
    #: The market as it stood when this order was accepted.
    #:
    #: Costs are estimated against THIS bar, not the one the order fills
    #: against, and the difference is not cosmetic: `BarFillModel` derives
    #: `slip_per_share` from the cost estimate and adds it to the trigger
    #: price, so the reference bar **sets the fill price**. The backtester
    #: estimates against the bar the decision was made on
    #: (`engine._Pending.reference_bar`); a venue estimating against the bar it
    #: is filling on would price every paper fill differently from the
    #: equivalent backtest fill, and the claim that paper and backtest share a
    #: code path would be false while looking true.
    #:
    #: None only before this venue has seen any bar for the instrument, which
    #: is the very first submission. Counted rather than hidden.
    reference_bar: OhlcvBar | None = None
    filled_quantity: Decimal = Decimal(0)
    filled_value: Decimal = Decimal(0)
    updated_at: dt.datetime = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)

    @property
    def average_fill_price(self) -> Decimal | None:
        if self.filled_quantity <= 0:
            return None
        return self.filled_value / self.filled_quantity

    @property
    def remaining(self) -> Decimal:
        return self.request.quantity - self.filled_quantity

    def as_status(self) -> PaperOrderStatus:
        return PaperOrderStatus(
            broker_order_id=self.broker_order_id,
            client_order_id=self.request.client_order_id,
            status=self.status,
            filled_quantity=self.filled_quantity,
            average_fill_price=self.average_fill_price,
            updated_at=self.updated_at,
        )


@dataclass
class _Holding:
    #: Signed, as a broker reports it: negative for a short. ``cost_basis``
    #: carries the same sign, so the average price is positive either way.
    quantity: Decimal
    cost_basis: Decimal

    @property
    def average_price(self) -> Decimal:
        if self.quantity == 0:
            return Decimal(0)
        return self.cost_basis / self.quantity


@dataclass
class PaperBroker:
    """A simulated venue holding its own book.

    ``costs`` and ``fills`` are the same models the backtester runs, taken
    rather than constructed: a paper venue with its own cost assumptions would
    produce paper results that cannot be compared with any backtest, which
    defeats the point of having one.
    """

    account_id: str
    costs: CostModel
    fills: FillModel
    starting_cash: Decimal
    settings: Settings | None = None
    symbols: dict[int, str] = field(default_factory=dict)

    _cash: Decimal = field(init=False)
    _holdings: dict[int, _Holding] = field(init=False, default_factory=dict)
    _orders: dict[str, _Resting] = field(init=False, default_factory=dict)
    _by_client_id: dict[str, str] = field(init=False, default_factory=dict)
    _last_prices: dict[int, Decimal] = field(init=False, default_factory=dict)
    _as_of: dt.datetime = field(init=False)
    _sequence: int = field(init=False, default=0)
    _reference_bars: dict[int, OhlcvBar] = field(init=False, default_factory=dict)
    #: Orders accepted before this venue had ever seen a bar for the
    #: instrument, so their cost was estimated against the filling bar.
    #: Reported rather than hidden: it is the one case where a paper fill can
    #: legitimately differ from the backtester's.
    orders_without_reference: int = field(init=False, default=0)
    _fills: list[Fill] = field(init=False, default_factory=list)
    #: Borrow charged at the latest session's close, by instrument. A broker
    #: reports these as account activity; the caller's book applies them as it
    #: applies fills, or its cash drifts from this venue's by exactly the fee.
    session_borrow: dict[int, Decimal] = field(init=False, default_factory=dict)
    borrow_annual_rate: Decimal = ASSUMED_BORROW_ANNUAL_RATE

    def __post_init__(self) -> None:
        settings = self.settings or get_settings()
        if not settings.orders_are_simulated:
            # Checked here rather than at the call site, per ADR-0004: an
            # adapter that trusts its caller about which mode it is in has no
            # defence against being called from the wrong one.
            raise PaperTradingRefused(
                f"PaperBroker constructed with trading_mode={settings.trading_mode}; "
                "a simulated venue must never be reachable where real orders can be placed"
            )
        if self.starting_cash <= 0:
            raise ValueError("starting_cash must be positive")
        self._cash = self.starting_cash
        self._as_of = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)

    def restore(
        self,
        *,
        cash: Decimal,
        holdings: Mapping[int, tuple[Decimal, Decimal]],
        orders: Sequence[OrderInFlight] = (),
    ) -> None:
        """Put the venue back where a previous process left it.

        A real broker needs nothing of the sort: its book is its own and
        survives our restart, which is the whole reason reconciliation is worth
        running. **A simulated venue has no memory**, so without this a paper
        run resumed from a record would reconcile a restored book against an
        empty one and halt on the first session -- not a drift, just the venue
        having forgotten.

        **The limitation this creates, stated rather than buried.** At the
        restart boundary our book and the venue's come from the *same* recorded
        rows, so the first session after a restart cannot detect a drift that
        happened across it. Every session after that one evolves the two
        independently again and drift is detectable as before. A paper venue
        cannot do better: the alternative is to give the simulation its own
        persistence, which would be a second record claiming to be an
        independent authority while still being written by this process.

        Refuses a venue that has already traded. Restoring over a live book
        would discard fills it has reported to us, which is the one thing a
        venue must never do.

        **Orders still resting are restored too** (added 2026-11-26). Without
        them every order in flight at a restart was dropped: a book run one
        process per session placed 379 orders over 144 sessions and filled
        none (`docs/PLAN_FROM_BOOK_2026-11-26.md`). They keep their broker ids,
        because ``advance`` works through resting orders in id order and the
        order of fills decides which one a short cash balance can afford.
        """
        if self._holdings or self._fills or self._sequence:
            raise ValueError(
                f"{self.account_id} has already traded ({len(self._fills)} fills, "
                f"{len(self._holdings)} holdings); restoring over a book in use would "
                "discard fills already reported, so a restore belongs before the first "
                "session or not at all"
            )
        if cash < 0:
            raise ValueError(f"cannot restore a negative cash balance of {cash}")
        self._cash = cash
        for instrument_id, (quantity, average_price) in holdings.items():
            # Signed, as the venue reports it: a short restores as negative.
            if quantity == 0:
                raise ValueError(
                    f"instrument {instrument_id} restored with quantity {quantity}; "
                    "a holding of nothing is an absence, and absences are not restored"
                )
            self._holdings[instrument_id] = _Holding(
                quantity=quantity,
                # Reconstructed from the average, because that is what a
                # broker reports and what reconciliation compares. The true
                # cost basis including commission is in `executions`; using it
                # here would make the venue disagree with our book by exactly
                # the commission, every restart.
                cost_basis=quantity * average_price,
            )
        prefix = f"{self.account_id}-"
        for flight in sorted(orders, key=lambda item: item.broker_order_id):
            if not flight.broker_order_id.startswith(prefix):
                raise ValueError(
                    f"order {flight.broker_order_id!r} was not issued by account "
                    f"{self.account_id!r}; restoring another venue's order would invent one"
                )
            if flight.broker_order_id in self._orders:
                raise ValueError(f"order {flight.broker_order_id!r} restored twice")
            sequence = int(flight.broker_order_id.removeprefix(prefix))
            if flight.reference_bar is None:
                self.orders_without_reference += 1
            self._orders[flight.broker_order_id] = _Resting(
                order_id=sequence,
                broker_order_id=flight.broker_order_id,
                request=flight.request,
                status=OrderStatus.NEW,
                updated_at=self._as_of,
                reference_bar=flight.reference_bar,
            )
            self._by_client_id[flight.request.client_order_id] = flight.broker_order_id
            # New orders continue the numbering, so a restored order and a new
            # one can never share an id or swap places in `advance`.
            self._sequence = max(self._sequence, sequence)

    # -- BrokerProvider ------------------------------------------------------

    @property
    def name(self) -> str:
        return "paper"

    #: Whether this venue accepts fractional quantities.
    #:
    #: False, and not a placeholder: a venue that silently accepts 10.4 shares
    #: makes every sizing result untestable against a real broker that would
    #: have rejected it. The sizer already has `allow_fractional_shares`.
    supports_fractional_shares: bool = field(default=False, init=False)
    supports_extended_hours: bool = field(default=False, init=False)

    def get_account(self) -> PaperAccount:
        return PaperAccount(
            account_id=self.account_id,
            cash=self._cash,
            equity=self.equity,
            # No margin is modelled. Buying power is cash less twice the
            # shorts' value (each is collateralised by its proceeds and as
            # much again), which is cash itself for a book with no short.
            # Never above cash: that would invent a credit line.
            buying_power=self.buying_power,
            maintenance_margin=Decimal(0),
            as_of=self._as_of,
        )

    def list_positions(self) -> tuple[PaperPosition, ...]:
        out: list[PaperPosition] = []
        for instrument_id, holding in sorted(self._holdings.items()):
            if holding.quantity == 0:
                continue
            price = self._last_prices.get(instrument_id, holding.average_price)
            out.append(
                PaperPosition(
                    instrument_id=instrument_id,
                    symbol=self.symbols.get(instrument_id, str(instrument_id)),
                    quantity=holding.quantity,
                    average_price=holding.average_price,
                    market_value=holding.quantity * price,
                )
            )
        return tuple(out)

    def submit_order(self, order: object, client_order_id: str) -> PaperOrderStatus:
        """Accept an order. **Fills nothing** -- see the module docstring."""
        if not isinstance(order, OrderRequest):
            raise TypeError(f"PaperBroker requires an OrderRequest, got {type(order).__name__}")
        if order.client_order_id != client_order_id:
            raise ValueError(
                f"client_order_id mismatch: order carries {order.client_order_id!r}, "
                f"submission says {client_order_id!r}. The id is the idempotency key and "
                "two values for it make a retry unsafe"
            )
        existing = self._by_client_id.get(client_order_id)
        if existing is not None:
            resting = self._orders[existing]
            if resting.request != order:
                # The dangerous case: the same idempotency key for a different
                # order. Returning the old status would silently drop the new
                # order; accepting it would make the key meaningless.
                raise ValueError(
                    f"client_order_id {client_order_id!r} was already used for a different "
                    "order; an idempotency key cannot identify two intentions"
                )
            return resting.as_status()

        held = self._holdings.get(order.instrument_id)
        # **One fractional order is accepted: closing a whole fractional
        # holding.** A split leaves fractions (163 shares x 1.5 = 244.5), and
        # a real broker pays the fraction out rather than leave it held for
        # ever. Refusing the sale left 0.125 of a share open in a 2003-2019
        # swing run for thirteen years, holding one of its twelve position
        # slots (found 2026-12-13). The order must close the holding exactly:
        # a fractional *entry*, or a part of a fractional holding, is still
        # refused, because no real broker would take it.
        closes_a_fraction = (
            not order.is_entry and held is not None and abs(held.quantity) == order.quantity
        )
        if (
            not self.supports_fractional_shares
            and order.quantity != order.quantity.to_integral_value()
            and not closes_a_fraction
        ):
            raise ValueError(
                f"fractional quantity {order.quantity} rejected: this venue does not support "
                "fractional shares, and accepting it would make the result untestable against "
                "a real broker"
            )

        self._sequence += 1
        broker_order_id = f"{self.account_id}-{self._sequence:06d}"
        reference = self._reference_bars.get(order.instrument_id)
        if reference is None:
            self.orders_without_reference += 1
        resting = _Resting(
            order_id=self._sequence,
            broker_order_id=broker_order_id,
            request=order,
            status=OrderStatus.NEW,
            updated_at=self._as_of,
            reference_bar=reference,
        )
        self._orders[broker_order_id] = resting
        self._by_client_id[client_order_id] = broker_order_id
        return resting.as_status()

    def order_history(self) -> tuple[tuple[OrderRequest, PaperOrderStatus], ...]:
        """Every order this venue has accepted, in id order, with its status.

        What a recorder needs to write the venue's orders down: the request as
        sent, and what has happened to it. Returned as values so a caller
        cannot move an order by assignment.
        """
        return tuple(
            (resting.request, resting.as_status())
            for resting in sorted(self._orders.values(), key=lambda r: r.broker_order_id)
        )

    def cancel_order(self, broker_order_id: str) -> PaperOrderStatus:
        resting = self._orders.get(broker_order_id)
        if resting is None:
            raise KeyError(f"unknown order {broker_order_id!r}")
        if resting.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.EXPIRED):
            # Idempotent: cancelling a finished order is a no-op, not an error.
            # A caller retrying a cancel after a timeout must not be punished.
            return resting.as_status()
        resting.status = OrderStatus.CANCELLED
        resting.updated_at = self._as_of
        return resting.as_status()

    def get_order(self, broker_order_id: str) -> PaperOrderStatus:
        resting = self._orders.get(broker_order_id)
        if resting is None:
            raise KeyError(f"unknown order {broker_order_id!r}")
        return resting.as_status()

    def is_market_open(self) -> bool:
        """Always False between sessions, because this venue has no intraday clock.

        A paper venue that claimed the market was open would invite a caller to
        place an order expecting it to fill now. Orders rest until
        :meth:`advance` is called with the next session's bar.
        """
        return False

    # -- the venue's own clock ----------------------------------------------

    @property
    def buying_power(self) -> Decimal:
        """Cash less twice the shorts' value: no position funded beyond equity."""
        owed = sum(
            (
                -holding.quantity * self._last_prices.get(i, holding.average_price)
                for i, holding in self._holdings.items()
                if holding.quantity < 0
            ),
            Decimal(0),
        )
        return self._cash - 2 * owed

    @property
    def equity(self) -> Decimal:
        total = self._cash
        for instrument_id, holding in self._holdings.items():
            price = self._last_prices.get(instrument_id, holding.average_price)
            total += holding.quantity * price
        return total

    @property
    def executed_fills(self) -> tuple[Fill, ...]:
        """Every fill this venue has produced, in order.

        Named `executed_fills` rather than `fills` because `fills` is the
        injected FillModel -- a property of that name shadowed the model and
        mypy caught it. Keeping both names distinct matters more than brevity:
        one decides whether an order fills, the other records that it did.
        """
        return tuple(self._fills)

    def apply_splits(self, ratios: Mapping[int, Decimal]) -> None:
        """Restate holdings and resting orders for splits with this ex-date.

        **A real broker does this to the real account**, and a paper venue that
        does not will drift from our book after every split. Found on
        2026-10-18 by replaying the backtester's own orders through this venue:
        1,456 of 1,457 fills agreed, and the single disagreement was an exit of
        312 shares against a venue holding 208 -- a 3-for-2 split on 2014-05-20
        that the engine had applied and the venue had not.

        It is the case `ExecutionService` names, inverted: there the worry is a
        corporate action the broker applied and we missed. Here we applied it
        and the venue did not, which reconciliation would correctly halt on.

        Called **before** the session's fills, for the reason the engine gives:
        the session's own prints are already post-split, so marking a pre-split
        share count against a post-split price reports a loss the holder never
        took.

        The cost basis is unchanged in total and divided per share, so a split
        moves no money -- which is the whole point of one.
        """
        for instrument_id, ratio in ratios.items():
            if ratio <= 0:
                continue
            holding = self._holdings.get(instrument_id)
            if holding is not None:
                # Quantity scales and the TOTAL basis does not: a 3-for-2 leaves
                # the holder with the same money in the same company.
                holding.quantity *= ratio
            for resting in self._orders.values():
                if resting.request.instrument_id == instrument_id and resting.status in (
                    OrderStatus.NEW,
                    OrderStatus.PARTIALLY_FILLED,
                ):
                    # A resting order is restated, not cancelled: yesterday's
                    # decision was about a share of the account and the split
                    # did not change it.
                    resting.request = replace(
                        resting.request, quantity=resting.request.quantity * ratio
                    )
                    resting.filled_quantity *= ratio
            if instrument_id in self._last_prices:
                self._last_prices[instrument_id] /= ratio

    def advance(self, session_date: dt.date, bars: dict[int, OhlcvBar]) -> tuple[Fill, ...]:
        """Trade one session's bars against the resting orders.

        Returns the fills produced. Orders that could not fill in full are
        **cancelled**, not carried: ``TimeInForce.DAY`` means the day, and a
        remainder surviving to tomorrow is a GTC order nobody asked for.
        """
        self._as_of = dt.datetime.combine(session_date, dt.time(20, 0), tzinfo=dt.UTC)
        produced: list[Fill] = []
        for resting in sorted(self._orders.values(), key=lambda r: r.broker_order_id):
            if resting.status not in (OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED):
                continue
            bar = bars.get(resting.request.instrument_id)
            if bar is None:
                # No print for this instrument today. The order neither fills
                # nor expires: a venue does not cancel an order because a
                # symbol did not trade, and treating silence as a cancel would
                # invent an event.
                continue
            self._last_prices[resting.request.instrument_id] = bar.close
            fill = self._attempt(resting, bar)
            if fill is not None:
                produced.append(fill)
        for instrument_id, bar in bars.items():
            self._last_prices[instrument_id] = bar.close
            # Recorded AFTER the fills, so an order submitted between this
            # advance and the next references this session's bar -- which is
            # the one its caller decided on.
            self._reference_bars[instrument_id] = bar
        self._charge_borrow(bars)
        self._expire_day_orders()
        self._fills.extend(produced)
        return tuple(produced)

    def _charge_borrow(self, bars: Mapping[int, OhlcvBar]) -> None:
        """Charge each short held at this close a session's borrow on its value.

        Only on a session with a print: a name that did not trade is not
        marked, and charging it at a stale price would invent a value.
        """
        self.session_borrow = {}
        for instrument_id, holding in sorted(self._holdings.items()):
            bar = bars.get(instrument_id)
            if holding.quantity >= 0 or bar is None:
                continue
            fee = -holding.quantity * bar.close * self.borrow_annual_rate / SESSIONS_PER_YEAR
            self.session_borrow[instrument_id] = fee
            self._cash -= fee

    def _attempt(self, resting: _Resting, bar: OhlcvBar) -> Fill | None:
        remaining = resting.remaining
        if remaining <= 0:
            return None
        probe = OrderRequest(
            client_order_id=resting.request.client_order_id,
            portfolio_id=resting.request.portfolio_id,
            instrument_id=resting.request.instrument_id,
            side=resting.request.side,
            order_type=resting.request.order_type,
            quantity=remaining,
            limit_price=resting.request.limit_price,
            stop_price=resting.request.stop_price,
            time_in_force=resting.request.time_in_force,
            intent=resting.request.intent,
            parent_position_id=resting.request.parent_position_id,
        )
        # Participation passed here too, per ADR-0028. **The paper venue must
        # not be cheaper than the backtest it exists to validate**: a strategy
        # promoted on paper fills that paid no size penalty would be promoted on
        # exactly the flattered number the backtest no longer uses.
        reference = resting.reference_bar or bar
        cost = self.costs.estimate(probe, reference, reference.close * reference.volume)
        simulated = self.fills.simulate(probe, bar, cost)
        if simulated is None:
            return None
        if simulated.quantity <= 0:
            return None
        affordable = self._affordable(probe.side, simulated)
        if affordable <= 0:
            return None
        if affordable < simulated.quantity:
            simulated = Fill(
                order_id=simulated.order_id,
                instrument_id=simulated.instrument_id,
                side=simulated.side,
                quantity=affordable,
                price=simulated.price,
                filled_at=simulated.filled_at,
                commission=simulated.commission * affordable / simulated.quantity,
                slippage=simulated.slippage,
                venue=simulated.venue,
            )
        applied = Fill(
            # The venue's own id, not the fill model's: the model is handed a
            # probe order and has no idea what this venue called it.
            order_id=resting.order_id,
            instrument_id=simulated.instrument_id,
            side=simulated.side,
            quantity=simulated.quantity,
            price=simulated.price,
            filled_at=self._as_of,
            commission=simulated.commission,
            slippage=simulated.slippage,
            venue=self.name,
        )
        self._apply(applied)
        resting.filled_quantity += applied.quantity
        resting.filled_value += applied.price * applied.quantity
        resting.status = (
            OrderStatus.FILLED if resting.remaining <= 0 else OrderStatus.PARTIALLY_FILLED
        )
        resting.updated_at = self._as_of
        return applied

    def _affordable(self, side: OrderSide, fill: Fill) -> Decimal:
        """How much of this fill the book can actually take.

        An opening order -- a buy, or a short sale -- is capped by buying
        power, and a closing one by the quantity held on its side. Each is a
        refusal a real venue makes, and allowing any to go negative would
        produce a book that cannot exist -- which is worse than a rejected
        order because it reconciles against nothing.

        **A name is held on one side at a time.** A buy against a short, or a
        short sale against a long, fills nothing: the first is a cover sent as
        the wrong order, the second would net a long the caller still manages.

        Each opening share costs ``price + commission`` of buying power either
        way: a buy spends it; a short sale adds ``price - commission`` to cash
        and owes ``price`` back, held twice over.
        """
        held = self._holdings.get(fill.instrument_id)
        quantity = held.quantity if held else Decimal(0)
        if side in (OrderSide.BUY, OrderSide.SELL_SHORT):
            if (quantity < 0) if side is OrderSide.BUY else (quantity > 0):
                return Decimal(0)
            unit = fill.price + (fill.commission / fill.quantity if fill.quantity else Decimal(0))
            if unit <= 0:
                return Decimal(0)
            affordable = self.buying_power / unit
            if not self.supports_fractional_shares:
                affordable = affordable.to_integral_value(rounding="ROUND_DOWN")
            return min(fill.quantity, max(affordable, Decimal(0)))
        if side is OrderSide.SELL:
            return min(fill.quantity, max(quantity, Decimal(0)))
        return min(fill.quantity, max(-quantity, Decimal(0)))

    def _apply(self, fill: Fill) -> None:
        holding = self._holdings.setdefault(
            fill.instrument_id, _Holding(quantity=Decimal(0), cost_basis=Decimal(0))
        )
        if fill.side in (OrderSide.BUY, OrderSide.SELL_SHORT):
            sign = 1 if fill.side is OrderSide.BUY else -1
            holding.quantity += sign * fill.quantity
            holding.cost_basis += sign * fill.gross_value
        else:
            # Cost basis reduces proportionally, so the average price of what
            # remains is unchanged by a partial sale or cover. Reducing it by
            # proceeds instead would make a profitable sale look like it cut
            # the basis of the remainder, and the broker's average_price is
            # exactly what reconciliation compares.
            size = abs(holding.quantity)
            share = fill.quantity / size if size > 0 else Decimal(0)
            holding.cost_basis -= holding.cost_basis * share
            holding.quantity -= fill.quantity if holding.quantity > 0 else -fill.quantity
        self._cash += fill.net_value
        if holding.quantity == 0:
            self._holdings.pop(fill.instrument_id, None)

    def _expire_day_orders(self) -> None:
        for resting in self._orders.values():
            if resting.status in (OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED):
                resting.status = OrderStatus.CANCELLED
                resting.updated_at = self._as_of
