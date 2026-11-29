"""What a horizon's entry rule saw at a close, for every security it watches.

The Opportunities screen answers *"what would this horizon consider today, and
why or why not"*. The paper book already records what it bought and what it
refused; those are the candidates the rule raised. This records the rest of the
universe beside them -- every security the rule was watching, and where each
stood -- so the screen can show the ones that did not signal and how far each
is from doing so.

**Written by the nightly run, read by the dashboard.** The rejected
alternative was to compute it when the page opens, from the corpus and the
capture record: that is a second implementation of the rule, which can
disagree with the one that decided, and two copies of this rule already
disagreed once (``tests/unit/test_one_crossover_rule.py``). Recording what the
deciding rule held at the close makes the screen a reading of the decision
rather than a reconstruction of it. It also costs the page nothing, where a
live scan of the corpus was measured at about 3.5 seconds a security.

**Volatility is recorded because it is the one measured signal that survives**
(``docs/SIGNAL_SCOREBOARD.md``, ``realized_vol_60``): lower 60-session
volatility predicted higher returns in a registered out-of-sample test (§35),
and as a portfolio it was not profitable (§37). It is shown as evidence about
a security, never as a reason the rule acted -- the rule does not read it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from tradeit.analytics.kernels import realized_volatility
from tradeit.backtesting.baselines import MovingAverageCross

__all__ = ["VOLATILITY_SESSIONS", "RuleObservation", "observe_crossover"]

#: The scoreboard's ``realized_vol_60``: annualised standard deviation of 60
#: sessions of log returns. Not a parameter of anything that trades.
VOLATILITY_SESSIONS = 60


@dataclass(frozen=True)
class RuleObservation:
    """One security at one close, as the rule held it.

    ``excluded`` names why the rule was not shown this security at all (the
    splice refused it); every other field is then None or False. ``printed``
    is False when the security had no bar at this close, so its means are
    from an earlier one.
    """

    instrument_id: int
    session_date: dt.date
    sessions_held: int
    close: Decimal | None
    fast_mean: Decimal | None
    slow_mean: Decimal | None
    above: bool | None
    crossed_up: bool
    printed: bool
    volatility_60: float | None
    excluded: str | None = None


def _volatility(closes: tuple[Decimal, ...]) -> float | None:
    if len(closes) <= VOLATILITY_SESSIONS:
        return None
    window = np.array([float(c) for c in closes[-(VOLATILITY_SESSIONS + 1) :]])
    with np.errstate(divide="ignore", invalid="ignore"):
        value = float(realized_volatility(window, VOLATILITY_SESSIONS)[-1])
    return value if np.isfinite(value) else None


def observe_crossover(
    rule: MovingAverageCross,
    session_date: dt.date,
    universe: Collection[int],
    *,
    printed: Collection[int],
    crossed_up: Collection[int],
    excluded: Mapping[int, str],
) -> list[RuleObservation]:
    """Every security in ``universe`` after the rule has seen ``session_date``.

    ``crossed_up`` is the rule's own output for the session -- the instruments
    it raised as candidates -- not re-derived here, so a candidate on the
    screen is exactly a candidate the book was offered.
    """
    out: list[RuleObservation] = []
    for instrument_id in sorted(universe):
        if instrument_id in excluded:
            out.append(
                RuleObservation(
                    instrument_id=instrument_id,
                    session_date=session_date,
                    sessions_held=0,
                    close=None,
                    fast_mean=None,
                    slow_mean=None,
                    above=None,
                    crossed_up=False,
                    printed=False,
                    volatility_60=None,
                    excluded=excluded[instrument_id],
                )
            )
            continue
        reading = rule.reading(instrument_id)
        out.append(
            RuleObservation(
                instrument_id=instrument_id,
                session_date=session_date,
                sessions_held=reading.sessions if reading else 0,
                close=reading.closes[-1] if reading else None,
                fast_mean=reading.fast_mean if reading else None,
                slow_mean=reading.slow_mean if reading else None,
                above=reading.above if reading else None,
                crossed_up=instrument_id in crossed_up,
                printed=instrument_id in printed,
                volatility_60=_volatility(reading.closes) if reading else None,
            )
        )
    return out
