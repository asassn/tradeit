"""Stops, trailing and exits: the ladder a stop climbs and the reasons to leave.

Everything here implements parameters ``ExitConfig`` already declares. Nothing
in this module invents a threshold, and the one cross-parameter coherence
requirement — that breakeven cannot sit above the trailing activation — is
already enforced by the configuration itself.

The ladder
----------

A stop occupies one of three stages, and it climbs them in order:

* **initial** — where the position opened, and the only stop that defines the
  R it is measured in
* **breakeven** — at ``move_stop_to_breakeven_at_r``, the stop moves to entry
  and the trade becomes free
* **trailing** — at ``activate_trailing_at_r``, the stop follows the highest
  price seen since entry, ``trailing_stop_atr_multiple`` ATRs below it

**A stop never moves away from the price.** Up for a long, down for a short.
Every proposal passes through :func:`ratchet`, so no policy can loosen one --
not a shrinking ATR, not a lower high after a data correction, not a stage
regression when an R multiple falls back below its trigger. This is the
invariant the module exists to hold, and it is asserted as a property test over
generated price paths rather than trusted to the call sites that honour it.

**R is measured against the initial stop, never the current one.** Measuring
against a trailed stop shrinks the denominator as the trade works, so a
position would report a larger R the more its stop had already climbed — and
``take_partial_profit_at_r`` would fire on the trail rather than on the profit.
This is why ``PositionState`` carries ``initial_stop_price`` separately.

**A short is the same ladder, mirrored, with the same settings**
(``docs/SHORT_SIDE_DESIGN.md`` §5, 2026-12-02). Its stop sits above entry; R is
``(entry - last) / (initial stop - entry)``; breakeven moves the stop *down* to
entry; the trail hangs ``k`` ATR above the *low* since entry; the stop is hit
when the price rises to it; a target is reached when the price falls to it.
Until then a short was refused here, because nothing could open one and a
ladder that silently accepted it would have been untested. It is now tested
against the long ladder on mirrored paths (``tests/unit/test_portfolio_stops.py``),
not trusted. Rejected: separate settings for shorts, which would be strategy
parameters nobody chose.

Exit precedence
---------------

Several reasons can fire on the same bar. The order is fixed and deliberate:
**stop, then target, then time, then partial profit.** A bar that broke the
stop *and* touched the target is recorded as a stop, because resolving it the
other way books a win on a bar that also broke the stop, and the record would
flatter every violent day the strategy ever had.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from tradeit.core.enums import ExitReason, PositionStatus, Side
from tradeit.core.models import OhlcvBar
from tradeit.portfolio.base import PositionState
from tradeit.strategy.config import ExitConfig

#: The ladder's ATR period: the platform's declared one
#: (``IndicatorConfig.atr_period``), asserted equal by a test rather than read
#: from a config, because the callers that build a ladder hold an
#: ``ExitConfig`` and nothing else. Rejected: adding a period to
#: ``ExitConfig``, which would move the digest of every strategy and of every
#: archived run that cites one.
ATR_PERIOD = 14

#: Where an ATR is rounded before it reaches a stop. Six places is what the
#: record stores a price to (``NUMERIC(28, 6)``), so a stop computed here
#: survives a round trip through it unchanged, and the backtester and the paper
#: book, which compute it the same way, agree to the last digit.
ATR_QUANTUM = Decimal("0.000001")

__all__ = [
    "ATR_PERIOD",
    "AtrTracker",
    "ExitSignal",
    "StopContext",
    "StopLadder",
    "StopStage",
    "StopUpdate",
    "exit_quantity",
    "ratchet",
    "stop_rung",
]


def exit_quantity(held: Decimal, fraction: Decimal) -> Decimal:
    """How many shares an exit of ``fraction`` of ``held`` sells.

    **One rule for the backtest and the paper book.** Until 2026-12-12 they
    disagreed: the backtester rounded to the nearest share (``quantize``,
    half-even) and the paper loop rounded down, so a third of 220 shares sold
    73 in every published result and 72 on paper. Found by running the
    Retirement book both ways over 2022-2026; the books drifted apart from
    that one sale. The backtester's rule is the one kept, because the
    published results were measured with it -- changing it would move the
    archive.

    Its two edges, kept as they were: a fraction of 1 or more, or a rounded
    quantity above the holding, sells the holding; and a quantity that rounds
    to nothing also sells the holding, rather than leave a sale that cannot be
    placed (a third of one share).
    """
    quantity = (held * fraction).quantize(Decimal(1))
    if fraction >= 1 or quantity > held or quantity <= 0:
        return held
    return quantity


class StopStage:
    """The rungs a stop climbs. Strings, so they survive into a stored record."""

    INITIAL = "initial"
    BREAKEVEN = "breakeven"
    TRAILING = "trailing"


def stop_rung(side: Side, entry: Decimal, initial_stop: Decimal, stop: Decimal) -> str:
    """The rung a stop stands on, read from where it sits.

    Past the entry price, it trailed; moved from the initial stop but not past
    entry, it is the breakeven stop; otherwise it is the initial stop.

    **Read from the stop, not from the stage the ladder proposed this
    session.** :meth:`StopLadder.advance` reports the stage it *computed*, which
    falls back to ``breakeven`` when a trailed position slips under the trail
    trigger -- while :func:`ratchet` keeps the trailed stop in force. The rung a
    record or an exit label names is the one the stop is actually on, so both
    read it here, and cannot disagree.
    """
    sign = 1 if side is Side.LONG else -1
    if sign * (stop - entry) > 0:
        return StopStage.TRAILING
    if sign * (stop - initial_stop) > 0:
        return StopStage.BREAKEVEN
    return StopStage.INITIAL


def ratchet(current: Decimal, proposed: Decimal, side: Side = Side.LONG) -> Decimal:
    """The tighter of the two stops: a long's never moves down, a short's never up."""
    return max(current, proposed) if side is Side.LONG else min(current, proposed)


#: The exit a stop hit on each rung is recorded as.
_EXIT_FOR_RUNG = {
    StopStage.TRAILING: ExitReason.TRAILING_STOP,
    StopStage.BREAKEVEN: ExitReason.BREAKEVEN_STOP,
    StopStage.INITIAL: ExitReason.STOP_LOSS,
}


@dataclass(frozen=True, slots=True)
class StopContext:
    """What the ladder needs about a position that the position does not carry.

    ``high_since_entry`` is the running maximum of the *high* since the
    position opened, not of the close. A trail computed from closes ignores the
    intraday extreme it is supposed to follow.

    ``partial_profit_taken`` has no default: a caller that has not tracked it
    would otherwise scale out of the same position on every bar above the
    trigger.

    ``low_since_entry`` is the short's mirror of ``high_since_entry``: the
    extreme its trail follows. A short's trail without it is refused rather
    than computed from the high.
    """

    last_price: Decimal
    high_since_entry: Decimal
    sessions_held: int
    partial_profit_taken: bool
    atr: Decimal | None = None
    low_since_entry: Decimal | None = None


@dataclass(slots=True)
class _AtrState:
    previous_close: float
    #: True ranges collected until there are ``period`` of them to seed with.
    seed: list[float] = field(default_factory=list)
    value: float | None = None


@dataclass(slots=True)
class AtrTracker:
    """Wilder's average true range for every security it is shown, a session at a time.

    **Why this exists.** The ladder's trailing rung engages only when a stop
    context carries an ATR, and until 2026-12-05 no caller ever supplied one —
    not the backtester, not the paper book, not the plan — so no trailing stop
    ever ran on this platform (``docs/PROPOSAL_TRAILING_STOP_2026-12-05.md``,
    approved by the owner that day). One tracker, fed the same way by all three,
    so they cannot drift apart again.

    **Point in time.** :meth:`observe` takes one session's bars, and the value
    after it uses those bars and none later: the ATR a decision at a close sees
    is the one that close revealed.

    **Every security that prints, not only holdings.** A tracker started at the
    entry would be cold for the first ``period`` sessions of every position, and
    the trail would be absent exactly when nobody could see why.

    **Splits restate it.** :meth:`apply_splits` divides the previous close and
    the average by the ratio before the post-split bar arrives, as the
    holdings' own prices are restated; otherwise a two-for-one reads as a
    session with a 50% range and the trail jumps away from the price.

    The arithmetic is :func:`tradeit.analytics.kernels.atr`, incrementally: the
    first bar only supplies a previous close, the first value is the mean of
    ``period`` true ranges, and each later one is Wilder-smoothed. A session a
    security does not print is skipped, as the kernel skips a missing row. A
    test holds the two equal.
    """

    period: int = ATR_PERIOD
    _state: dict[int, _AtrState] = field(default_factory=dict)

    def observe(self, bars: Mapping[int, OhlcvBar]) -> None:
        """Advance every security that printed this session."""
        period = self.period
        for instrument_id, bar in bars.items():
            close = float(bar.close)
            state = self._state.get(instrument_id)
            if state is None:
                self._state[instrument_id] = _AtrState(previous_close=close)
                continue
            high, low, previous = float(bar.high), float(bar.low), state.previous_close
            true_range = max(high - low, abs(high - previous), abs(low - previous))
            state.previous_close = close
            if state.value is None:
                state.seed.append(true_range)
                if len(state.seed) == period:
                    state.value = sum(state.seed) / period
                    state.seed.clear()
            else:
                state.value = (state.value * (period - 1) + true_range) / period

    def apply_splits(self, ratios: Mapping[int, Decimal]) -> None:
        """Restate to the post-split share basis. Before the session's bars."""
        for instrument_id, ratio in ratios.items():
            state = self._state.get(instrument_id)
            if state is None or ratio <= 0:
                continue
            factor = float(ratio)
            state.previous_close /= factor
            state.seed = [value / factor for value in state.seed]
            if state.value is not None:
                state.value /= factor

    def atr(self, instrument_id: int) -> Decimal | None:
        """The ATR as of the last session observed, or None until it is warm.

        None is what the ladder already reads as "do not trail": a security
        with fewer than ``period`` true ranges behind it has no measured range
        to trail by, and inventing one would move a stop on a guess.
        """
        state = self._state.get(instrument_id)
        if state is None or state.value is None:
            return None
        return Decimal(repr(state.value)).quantize(ATR_QUANTUM)


@dataclass(frozen=True, slots=True)
class StopUpdate:
    """A proposed stop, the stage that produced it, and whether it moved."""

    instrument_id: int
    previous_stop: Decimal
    stop_price: Decimal
    stage: str
    reason: str

    @property
    def moved(self) -> bool:
        return self.stop_price != self.previous_stop


@dataclass(frozen=True, slots=True)
class ExitSignal:
    """A reason to leave, and how much of the position it applies to."""

    instrument_id: int
    reason: ExitReason
    fraction: Decimal
    detail: str

    def __post_init__(self) -> None:
        if not Decimal(0) < self.fraction <= Decimal(1):
            raise ValueError(
                f"exit fraction {self.fraction} is outside (0, 1]; an exit of none is not "
                "an exit and an exit of more than all is not a position"
            )


@dataclass(frozen=True, slots=True)
class StopLadder:
    """Advances stops and decides when a position leaves."""

    config: ExitConfig
    name: str = "stop_ladder"

    @property
    def parameters(self) -> dict[str, object]:
        return {
            "trailing_stop_atr_multiple": self.config.trailing_stop_atr_multiple,
            "activate_trailing_at_r": self.config.activate_trailing_at_r,
            "move_stop_to_breakeven_at_r": self.config.move_stop_to_breakeven_at_r,
            "time_stop_sessions": self.config.time_stop_sessions,
            "take_partial_profit_at_r": self.config.take_partial_profit_at_r,
            "partial_profit_fraction": self.config.partial_profit_fraction,
        }

    @staticmethod
    def _require_stops(position: PositionState) -> tuple[Decimal, Decimal]:
        if position.stop_price is None or position.initial_stop_price is None:
            raise ValueError(
                f"position {position.position_id} has no stop; its risk is undefined and "
                "no R multiple can be computed"
            )
        return position.stop_price, position.initial_stop_price

    def r_multiple(self, position: PositionState, last_price: Decimal) -> Decimal:
        """Profit in units of the risk originally taken.

        Against ``initial_stop_price``, never the current stop. See the module
        docstring for what measuring against the trail would do.
        """
        _, initial_stop = self._require_stops(position)
        initial_risk = position.sign * (position.average_entry_price - initial_stop)
        if initial_risk <= 0:
            where = "at or above" if position.side is Side.LONG else "at or below"
            raise ValueError(
                f"position {position.position_id} is {position.side} and opened with a "
                f"stop {where} entry; R is undefined"
            )
        return position.sign * (last_price - position.average_entry_price) / initial_risk

    def advance(self, position: PositionState, context: StopContext) -> StopUpdate:
        """Where the stop should sit now, given how far the trade has run."""
        current_stop, _ = self._require_stops(position)
        r = self.r_multiple(position, context.last_price)
        long = position.side is Side.LONG

        stage = StopStage.INITIAL
        proposed = current_stop
        reason = f"below {self.config.move_stop_to_breakeven_at_r:.2f}R; stop unchanged"

        if r >= Decimal(str(self.config.move_stop_to_breakeven_at_r)):
            stage = StopStage.BREAKEVEN
            proposed = position.average_entry_price
            reason = (
                f"{r:.2f}R reached {self.config.move_stop_to_breakeven_at_r:.2f}R; "
                "stop to breakeven"
            )

        if r >= Decimal(str(self.config.activate_trailing_at_r)) and context.atr is not None:
            extreme = context.high_since_entry if long else context.low_since_entry
            if extreme is None:
                raise ValueError(
                    f"position {position.position_id} is short and its context carries no "
                    "low since entry; a trail from the high would follow the wrong extreme"
                )
            distance = Decimal(str(self.config.trailing_stop_atr_multiple)) * context.atr
            trail = extreme - distance if long else extreme + distance
            # The trail is a *candidate*, not an instruction: early in the
            # trailing stage it often sits on the wrong side of breakeven, and
            # taking it would loosen a stop the ladder has already tightened.
            if (trail > proposed) if long else (trail < proposed):
                stage = StopStage.TRAILING
                proposed = trail
                reason = (
                    f"{r:.2f}R; trailing "
                    f"{self.config.trailing_stop_atr_multiple:.2f} ATR "
                    f"{'below' if long else 'above'} {extreme}"
                )

        return StopUpdate(
            instrument_id=position.instrument_id,
            previous_stop=current_stop,
            stop_price=ratchet(current_stop, proposed, position.side),
            stage=stage,
            reason=reason,
        )

    def evaluate_exit(self, position: PositionState, context: StopContext) -> ExitSignal | None:
        """The first exit reason that applies, in the declared precedence."""
        if position.status is not PositionStatus.OPEN:
            # Checked before the stop requirement: a closed position is allowed
            # to have no stop, and asking it for one would raise.
            return None

        current_stop, initial_stop = self._require_stops(position)
        long = position.side is Side.LONG

        if not self.config.price_exits:
            # Only the clock may close the position. The stop was still used
            # to size it, and is still carried, so the two arms of a
            # ladder-versus-hold comparison own the same amounts.
            return self._time_stop(position, context)

        if (context.last_price <= current_stop) if long else (context.last_price >= current_stop):
            return ExitSignal(
                instrument_id=position.instrument_id,
                reason=self._stop_reason(position, current_stop, initial_stop),
                fraction=Decimal(1),
                detail=(
                    f"price {context.last_price} at or {'below' if long else 'above'} "
                    f"stop {current_stop}"
                ),
            )

        r = self.r_multiple(position, context.last_price)

        if position.target_price is not None and (
            (context.last_price >= position.target_price)
            if long
            else (context.last_price <= position.target_price)
        ):
            return ExitSignal(
                instrument_id=position.instrument_id,
                reason=ExitReason.TARGET_REACHED,
                fraction=Decimal(1),
                detail=f"price {context.last_price} reached target {position.target_price}",
            )

        time_stop = self._time_stop(position, context)
        if time_stop is not None:
            return time_stop

        target = self.config.take_partial_profit_at_r
        if target is not None and not context.partial_profit_taken and r >= Decimal(str(target)):
            return ExitSignal(
                instrument_id=position.instrument_id,
                reason=ExitReason.PARTIAL_PROFIT,
                fraction=Decimal(str(self.config.partial_profit_fraction)),
                detail=f"{r:.2f}R reached the {target:.2f}R partial-profit trigger",
            )

        return None

    @staticmethod
    def _stop_reason(
        position: PositionState, current_stop: Decimal, initial_stop: Decimal
    ) -> ExitReason:
        """Which rung the stop that was hit stood on, read from where it sits.

        Past the entry price, it trailed; moved from the initial stop but not
        past entry, it is the breakeven stop; otherwise the initial stop. Until
        2026-12-05 the middle case was labelled a trailing stop, and since no
        trail had ever run, **every exit the record calls ``trailing_stop``
        before then was a breakeven exit** (``SIGNAL_SCOREBOARD.md`` §38).
        """
        return _EXIT_FOR_RUNG[
            stop_rung(position.side, position.average_entry_price, initial_stop, current_stop)
        ]

    def _time_stop(self, position: PositionState, context: StopContext) -> ExitSignal | None:
        if self.config.time_stop_sessions is None or (
            context.sessions_held < self.config.time_stop_sessions
        ):
            return None
        r = self.r_multiple(position, context.last_price)
        return ExitSignal(
            instrument_id=position.instrument_id,
            reason=ExitReason.TIME_STOP,
            fraction=Decimal(1),
            detail=(
                f"held {context.sessions_held} sessions, at the "
                f"{self.config.time_stop_sessions} limit, at {r:.2f}R"
            ),
        )
