"""The Retirement paper books: the stop ladder that met ADR-0042, and its yardstick.

Registered in ``docs/prereg/RETIREMENT_PAPER_2026-12-12.md`` before either book
decided anything. Asked for by the owner on 2026-12-12 (*"proceed to next
recommended step retirement paper portfolio"*).

**What this is.** ADR-0042 set the target as the market's return with smaller
losses. The one configuration measured to meet it is §38's stop-ladder arm
(``scripts/backtest_stop_ladder.py``): every 63 sessions, a seeded random fifth
of the eligible stocks, each held up to 63 sessions under the platform's stop
ladder. In 2020-2025 it averaged 8.16% a year with a 13.76% worst fall, against
3.63% and 34.82% for holding the same picks. In 2010-2019 it gave up return,
3.86% against 6.36%, for a worst fall of 12.42% against 23.68%.

**Two books, one set of picks.** ``LADDER`` is that arm. ``HOLD`` takes the
identical nominations -- the selection is a hash of seed, security and date,
so both books draw the same names -- and exits only on the 63-session clock.
The difference between them is the stop ladder and nothing else, which is the
comparison ADR-0042 asks every result to be read against.

**Why random selection.** No signal has passed (ADR-0040). Ranking by one
would claim a skill the record does not show; a random fifth is the honest
floor, and what the ladder adds to it is risk control, not stock picking.

**Every value is the measured one.** ``tests/unit/test_retirement_books.py``
pins each to ``scripts/backtest_lowvol_tilt.py`` and
``scripts/backtest_stop_ladder.py``, so the paper books cannot drift from what
was measured. Changing any of them is a new proposition, not an edit.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from tradeit.backtesting.factor import FactorTilt, Selection
from tradeit.core.calendar import get_calendar
from tradeit.portfolio.mandate import Mandate
from tradeit.reproducibility.versioning import content_hash
from tradeit.signals.sampling import common_grid
from tradeit.strategy.config import StrategyConfig
from tradeit.strategy.library import Finding

__all__ = [
    "DOLLAR_VOLUME_LOOKBACK",
    "FRACTION",
    "GRID_END",
    "HORIZON",
    "MANDATE",
    "MAX_ATR_PERCENT",
    "MIN_DOLLAR_VOLUME",
    "MIN_HISTORY",
    "PARTICIPATION",
    "SEED",
    "STOP_PCT",
    "STRATEGY",
    "VOLATILITY_LOOKBACK",
    "RetirementArm",
    "RetirementStrategy",
    "engine_config",
    "rebalance_dates",
    "selector",
]

MANDATE = Mandate.RETIREMENT
#: Sessions between rebalances, and the most a position is held.
HORIZON = 63
#: The share of eligible stocks nominated on each rebalance.
FRACTION = 0.2
SEED = 20260918
STOP_PCT = Decimal("0.08")
MIN_DOLLAR_VOLUME = Decimal(1_000_000)
DOLLAR_VOLUME_LOOKBACK = 20
VOLATILITY_LOOKBACK = 60
MIN_HISTORY = 100
MAX_ATR_PERCENT = 1.0
PARTICIPATION = Decimal("0.02")
#: The rebalance grid runs from the first decision session to here. **Fixed,
#: never "today"**: the grid counts every 63rd session from its start and drops
#: the last 63, so an end that moved each night would not move the dates, but
#: a fixed one makes that true by construction rather than by arithmetic. The
#: last session the exchange calendar holds.
GRID_END = dt.date(2035, 12, 31)


class RetirementArm(StrEnum):
    LADDER = "ladder"
    HOLD = "hold"


def engine_config(arm: RetirementArm) -> StrategyConfig:
    """The engine settings §38 measured each arm with, built the same way."""
    return StrategyConfig(
        name=f"stopladder_{arm.value}",
        exits={"time_stop_sessions": HORIZON, "price_exits": arm is RetirementArm.LADDER},
        sizing={"allow_pyramiding": False},
        costs={},
    )


def rebalance_dates(first_session: dt.date) -> frozenset[dt.date]:
    """Every 63rd exchange session from the book's first decision session."""
    return frozenset(common_grid(get_calendar(), first_session, GRID_END, HORIZON, HORIZON).dates)


def selector(
    first_session: dt.date,
    splits_on: Callable[[dt.date], Mapping[int, Decimal]],
) -> FactorTilt:
    """The nominating rule both books share. ``min_price`` is the platform's."""
    return FactorTilt(
        selection=Selection.RANDOM,
        rebalance_dates=rebalance_dates(first_session),
        splits_on=splits_on,
        volatility_lookback=VOLATILITY_LOOKBACK,
        fraction=FRACTION,
        min_history=MIN_HISTORY,
        min_price=Decimal(str(StrategyConfig(name="defaults").liquidity.min_price)),
        min_dollar_volume=MIN_DOLLAR_VOLUME,
        dollar_volume_lookback=DOLLAR_VOLUME_LOOKBACK,
        max_atr_percent=MAX_ATR_PERCENT,
        stop_pct=STOP_PCT,
        seed=SEED,
    )


@dataclass(frozen=True)
class RetirementStrategy:
    """What the screens say about the ladder arm: what it does, and its evidence.

    Beside the values it describes, and reading them, so a changed constant
    changes the card. It carries **no recorded promotion**: the registration
    promotes nothing, so it stands at Draft although it runs on paper, as the
    swing baseline did.
    """

    name: str
    title: str
    summary: str
    purpose: str
    standing: str
    #: What the first gate's findings mean for this strategy, beside them.
    gate_note: str
    caveat: str
    runs_in: tuple[str, ...]
    findings: tuple[Finding, ...]

    mandate: Mandate = MANDATE

    def engine_config(self) -> StrategyConfig:
        return engine_config(RetirementArm.LADDER)

    def parameters(self) -> dict[str, object]:
        """The definition as data: what the digest covers."""
        return {
            "name": self.name,
            "mandate": self.mandate.value,
            "entry": {
                "kind": "random_draw",
                "every_sessions": HORIZON,
                "fraction": FRACTION,
                "seed": SEED,
                "min_history": MIN_HISTORY,
                "min_dollar_volume": str(MIN_DOLLAR_VOLUME),
                "dollar_volume_lookback": DOLLAR_VOLUME_LOOKBACK,
                "volatility_lookback": VOLATILITY_LOOKBACK,
                "max_atr_percent": MAX_ATR_PERCENT,
            },
            "stop_pct": str(STOP_PCT),
            "engine_config": self.engine_config().digest,
        }

    @property
    def digest(self) -> str:
        return content_hash(self.parameters())


STRATEGY = RetirementStrategy(
    name="retirement_stop_ladder",
    title="Random picks with rising stop-losses",
    summary=(
        f"Every {HORIZON} trading days, about three months, picks a random fifth of the "
        f"stocks that qualify. Each is held for up to {HORIZON} trading days, with a stop "
        f"{STOP_PCT:.0%} below the purchase that rises with the price."
    ),
    purpose=(
        "It tests risk control, not stock picking. No signal has passed its tests, so the "
        "picks are random on purpose, and anything it gains or gives up against its "
        "yardstick comes from the stop-losses."
    ),
    standing=(
        "No stage has been recorded for it. It runs with practice money because it is the "
        "one set of rules whose worst fall measured well below holding's in both decades "
        "tested, and you asked to see whether that lasts on prices nobody had seen. A first "
        "written reading is due about December 2027, after four draws."
    ),
    gate_note=(
        "Its engine settings still switch on intraday prices by default. The picks and the "
        "stops are worked out from daily prices, so this changes nothing it trades; it is "
        "left as registered, because changing a setting would make a different version from "
        "the one being watched."
    ),
    caveat=(
        "Random picks, on purpose: no stock-picking signal has passed its tests. Being "
        "drawn says nothing about a stock."
    ),
    runs_in=("retirement-ladder-paper", "retirement-hold-paper"),
    findings=(
        Finding(
            source="docs/TRAILING_STOP_RERUN_2026-12-06.md",
            recorded=dt.date(2026, 12, 6),
            text=(
                "Over 2020-2025 it earned 8.16% a year with a worst fall of 13.8%, against "
                "3.63% and 34.8% for holding the same picks without stops."
            ),
            caveat="In sample: the average of four random samples, not a registered test.",
        ),
        Finding(
            source="docs/TRAILING_STOP_RERUN_2026-12-06.md",
            recorded=dt.date(2026, 12, 6),
            text=(
                "Over 2010-2019, when prices mostly rose, it earned less: 3.86% a year "
                "against 6.36%. Its worst fall was still about half, 12.4% against 23.7%."
            ),
            caveat="In sample: the average of four random samples, not a registered test.",
        ),
        Finding(
            source="docs/prereg/RETIREMENT_PAPER_2026-12-12.md",
            recorded=dt.date(2026, 12, 12),
            text=(
                "On the stocks these portfolios draw from, over 2022 to September 2026, it "
                "earned 3.77% a year with a worst fall of 11.4%, against 5.48% and 27.2% for "
                "its yardstick."
            ),
            caveat="In sample, and recorded as context rather than evidence.",
        ),
    ),
)
