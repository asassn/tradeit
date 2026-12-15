"""The strategies that exist, each defined once.

Until 2026-11-28 the swing strategy had no definition anywhere. Its engine
settings were ``StrategyConfig(name="ma_cross_baseline")``, whose digest
covers risk and sizing but **not the rule**: the 50- and 200-session windows
and the 8% stop were literals in ``scripts/paper_live_shape.py``, and the
Opportunities screen restated them in a constant pinned by a regex. Three
places, one rule, nothing tying them together -- the shape that had just let
a split fix reach some copies of the rule and not others
(``tests/unit/test_one_crossover_rule.py``).

So a :class:`StrategyDefinition` holds all of it: the entry rule's
parameters, the stop, the engine settings, the mandate, and a digest over the
lot. The nightly run builds its rule *from* it, and the Opportunities and
Strategies screens read it, so a changed parameter changes all three or none.
This is ``STRATEGY_BUILDER.md`` §9 item 1 -- "a strategy definition is a new,
versioned, content-hashed object; the existing config becomes one of its
resolved outputs" -- for the one strategy that runs.

**In code, versioned by Git, rather than in a table.** The rejected
alternative was the ``strategy_versions`` table §9 item 2 anticipates. A
table is the right home once strategies are *created* without code -- the
builder's next slice -- but today every definition is code, and a row copied
from code is a second copy that can drift from it. When the builder writes
definitions, it writes them there; this module then becomes the seed.

*Since 2026-12-04* the builder writes files, not rows (ADR-0041 decision 5,
``tradeit.strategy.store``), and this module's versions are in that store too
-- pinned to it by ``tests/unit/test_strategy_store.py``, **not loaded from
it**, so nothing the dashboard writes can reach the nightly run.

**The stage is what was recorded, never inferred.** ``promotions`` is the
lifecycle history (``tradeit.strategy.lifecycle``), replayed through
:meth:`StrategyVersion.transition` so an illegal or uncited promotion cannot
even be written here. The swing baseline holds one, to ``VALIDATED``
(2026-12-02), and stands there -- although the paper book runs it, because the
book runs it to exercise the machinery, not because it earned paper trading.
Every rung above is a further claim; nobody has made one.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from tradeit.backtesting.baselines import MovingAverageCross
from tradeit.portfolio.mandate import Mandate
from tradeit.reproducibility.versioning import content_hash
from tradeit.strategy.config import StrategyConfig
from tradeit.strategy.lifecycle import Evidence, StrategyState, StrategyVersion

__all__ = [
    "LIBRARY",
    "RUNG_NEEDS",
    "SWING_BASELINE",
    "UNSERVED_HORIZONS",
    "CrossoverEntry",
    "Finding",
    "StrategyDefinition",
]


@dataclass(frozen=True)
class Finding:
    """One recorded result about a strategy, with where it is written down.

    ``caveat`` travels with the finding rather than in a footnote: a number
    whose limitation is elsewhere is read without it.
    """

    source: str
    recorded: dt.date
    text: str
    caveat: str | None = None


@dataclass(frozen=True)
class CrossoverEntry:
    """Enter when the ``fast``-session mean crosses above the ``slow`` one."""

    fast: int
    slow: int


@dataclass(frozen=True)
class StrategyDefinition:
    """Everything that decides what one strategy does, and what it has earned."""

    name: str
    title: str
    mandate: Mandate
    summary: str
    #: Why it exists. For the baseline that is the most important sentence on
    #: its card: it is a hurdle and a machinery exercise, not a candidate.
    purpose: str
    entry: CrossoverEntry
    stop_pct: Decimal
    engine_config_name: str
    #: The paper books that run it, by portfolio name.
    runs_in: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    #: Recorded promotions, oldest first. Replayed, never assumed.
    promotions: tuple[tuple[StrategyState, str, dt.datetime], ...] = field(default=())
    #: One sentence on why it stands where it stands.
    standing: str = ""
    #: The intraday timeframes the engine settings enable, when the strategy
    #: sets its own rather than taking ``TimeframeConfig``'s default. None
    #: takes the default.
    intraday_enabled: tuple[str, ...] | None = None
    #: This definition's version, and the digest of the one it replaced. A
    #: changed definition is a new version, never an edit of the old one.
    version_number: int = 1
    parent_digest: str | None = None
    #: What changed from the parent, in one sentence, with who approved it.
    revision: str = ""

    def engine_config(self) -> StrategyConfig:
        """The engine settings: risk, sizing, stop ladder, timeframes."""
        config = StrategyConfig(name=self.engine_config_name)
        if self.intraday_enabled is None:
            return config
        return config.model_copy(
            update={
                "timeframes": config.timeframes.model_copy(
                    update={"intraday_enabled": self.intraday_enabled}
                )
            }
        )

    def rule(self) -> MovingAverageCross:
        """The entry rule, built from this definition. ``splits_on`` is the
        caller's to set, and the rule refuses to run until it is."""
        return MovingAverageCross(
            fast=self.entry.fast, slow=self.entry.slow, stop_pct=self.stop_pct
        )

    def parameters(self) -> dict[str, Any]:
        """The definition as data: what the digest covers."""
        return {
            "name": self.name,
            "mandate": self.mandate.value,
            "entry": {
                "kind": "moving_average_cross",
                "fast": self.entry.fast,
                "slow": self.entry.slow,
            },
            "stop_pct": str(self.stop_pct),
            "engine_config": {
                "name": self.engine_config_name,
                "digest": self.engine_config().digest,
            },
        }

    @property
    def digest(self) -> str:
        return content_hash(self.parameters())

    def rule_parameters(self) -> dict[str, Any]:
        """What a trial of this definition tests: everything but its name.

        The trial key's half of the definition (``rule_trial_key``). The digest
        keeps the name, so two strategies stay distinct versions; a trial
        drops it, so a renamed copy is not a new experiment.
        """
        rule = self.parameters()
        del rule["name"]
        return rule

    def version(self) -> StrategyVersion:
        """This version at ``DRAFT``, walked through every recorded promotion.

        Raises if a recorded promotion is illegal or uncited, which is the
        point: the history in this file is checked by the same rules a
        promotion made anywhere else would be.
        """
        version = StrategyVersion(
            strategy_name=self.name,
            version=self.version_number,
            digest=self.digest,
            mandate=self.mandate,
            parent_digest=self.parent_digest,
        )
        for to, citation, when in self.promotions:
            version = version.transition(to, citation=citation, now=when)
        return version

    @property
    def history(self) -> tuple[Evidence, ...]:
        return self.version().history


#: What each rung asks for, in words, from ``STRATEGY_BUILDER.md`` §5 and the
#: readiness framework. Descriptions, not thresholds: no number here decides.
RUNG_NEEDS: dict[StrategyState, str] = {
    StrategyState.DRAFT: "Written down.",
    StrategyState.VALIDATED: (
        "Everything it refers to exists, and its timeframes are ones its horizon allows."
    ),
    StrategyState.BACKTESTING: (
        "Runs at all, on data whose survivorship classification permits the claim."
    ),
    StrategyState.OUT_OF_SAMPLE_TESTING: "A backtest worth testing further, cited by run.",
    StrategyState.PAPER_TRADING: "Holds up on data the backtest never saw.",
    StrategyState.ELIGIBLE_FOR_CAPITAL: (
        "A paper track record on the live code path that meets the readiness criteria."
    ),
    StrategyState.LIVE: (
        "The owner's written authorisation, through the live-trading interlock. "
        "Evidence alone never reaches it."
    ),
}

#: Horizons no strategy serves, and why. Statements about the system.
#: Retirement left this list on 2026-12-15, when its strategy joined the screens
#: (``tradeit.strategy.retirement.STRATEGY``).
UNSERVED_HORIZONS: dict[Mandate, str] = {
    Mandate.DAY: "Not running: it needs intraday prices the system does not have (ADR-0030).",
}

SWING_BASELINE = StrategyDefinition(
    name="ma_cross_baseline",
    title="Moving-average baseline",
    mandate=Mandate.SWING,
    summary=(
        "Buys when a stock's 50-day average price crosses above its 200-day average, "
        "with a stop 8% below the entry."
    ),
    purpose=(
        "A hurdle and a machinery exercise, never a candidate: it exists so the "
        "platform has something deliberately unimpressive to trade, and so anything "
        "proposed later has a floor to beat."
    ),
    entry=CrossoverEntry(fast=50, slow=200),
    stop_pct=Decimal("0.08"),
    engine_config_name="ma_cross_baseline",
    # Version 2, approved by the owner on 2026-11-29 ("Yes, remove it"). The
    # engine default enables 4h, which the swing mandate does not admit, so
    # version 1 failed its own first gate. Nothing reads the setting on this
    # strategy's path -- the rule reads daily bars -- and a paper book rebuilt
    # from 2026-10-01 with and without it placed identical orders
    # (docs/STRATEGY_BUILDER.md §8). Rejected: changing TimeframeConfig's
    # default, which would move the digest of every strategy and every
    # archived run that names one.
    intraday_enabled=("15m", "1h"),
    version_number=2,
    parent_digest="784817cd0b17eb7e208006a746a7f94c2e8b42a61cd43400e7823dbb4038f6d2",
    revision=(
        "Version 2 (29 Nov 2026, approved by the owner): the 4-hour timeframe was "
        "removed from its engine settings, because the swing horizon does not allow "
        "it. The rule reads daily prices only, so nothing it trades changed."
    ),
    runs_in=("swing-paper",),
    # Recorded 2026-12-02 on the owner's approval ("Yes, go ahead"). The gate
    # is re-run by tests/unit/test_strategy_library.py, so this row cannot
    # outlive a definition that stops passing it. VALIDATED claims only what
    # its rung asks: everything it refers to exists and its timeframes are
    # ones its horizon allows. It claims nothing about returns.
    promotions=(
        (
            StrategyState.VALIDATED,
            "tradeit.strategy.validate: no findings for version 2 (digest 739a8248); "
            "docs/STRATEGY_BUILDER.md §8; approved by the owner 2026-12-02",
            dt.datetime(2026, 12, 2, tzinfo=dt.UTC),
        ),
    ),
    findings=(
        Finding(
            source="docs/SIGNAL_SCOREBOARD.md",
            recorded=dt.date(2026, 9, 9),
            text=(
                "No strategy has been evaluated as a candidate; this baseline exists "
                "to exercise the machinery and to serve as a hurdle."
            ),
        ),
        # Re-measured with the trailing stop working (2026-12-06), which no
        # backtest had before: the ladder was never given an ATR. The figures
        # before that (1.91%, 3.82%, 7.77%; 13 of 22) are kept in
        # SPLIT_FIX_RERUN_2026-11-29.md, and the split-fix ones before them
        # (1.70%, 2.05%) in theirs. Replaced here, where the screen speaks in
        # the present about the strategy as it now runs.
        Finding(
            source="docs/TRAILING_STOP_RERUN_2026-12-06.md",
            recorded=dt.date(2026, 12, 6),
            text=(
                "On 27 stocks over 2010-2019 it earned 1.86% a year at a Sharpe ratio "
                "of -0.035: less than cash. Over 2003-2019 on 195 stocks, 4.15% a year "
                "with a worst fall of 25%. A random selection through the same stops "
                "earned 8.16% a year over 2020-2025."
            ),
            caveat=(
                "In sample, unregistered. Figures before 6 Dec 2026 (1.91%, 3.82%, "
                "7.77%) were measured with a trailing stop that never engaged; earlier "
                "ones (1.70%, 2.05%) also read stock splits as price falls."
            ),
        ),
        Finding(
            source="docs/TRAILING_STOP_RERUN_2026-12-06.md",
            recorded=dt.date(2026, 12, 6),
            text=(
                "Walk-forward over 2003-2019: in 13 of 23 one-year out-of-sample tests "
                "it kept at least half the edge it showed in the years before; in 10 "
                "it made money in sample and lost it out of sample."
            ),
        ),
        Finding(
            source="docs/ARM_RISK_RULES_RESULTS_2026-12-08.md",
            recorded=dt.date(2026, 12, 8),
            text=(
                "Since 8 Dec 2026 the paper book also limits adding to a holding and "
                "stops new buys after a day that loses 3%. Over 2003-2019 each cut the "
                "worst fall, to 23.9% and 24.5%, without lowering the return. A pause "
                "after a 15% fall was tested and declined: it held the book in cash, "
                "and the return fell from 4.15% to 0.42% a year."
            ),
            caveat=(
                "In sample. Together, measured on 9 Dec, the two gave 4.57% a year "
                "with a 23.4% worst fall. The daily limit triggered once in seventeen "
                "years."
            ),
        ),
        Finding(
            source="docs/DRAWDOWN_SCALE_RESULTS_2026-12-09.md",
            recorded=dt.date(2026, 12, 9),
            text=(
                "Halving new trades after a 10% fall, instead of stopping them, was "
                "tested and not recommended. It never stranded the book in cash and "
                "cut the worst fall every time, but in 2010-2025 it gave up slightly "
                "more return than it saved in fall."
            ),
            caveat=(
                "In sample, one setting, not re-tuned. Over 2003-2019 the trade was "
                "favourable: 5.7 points less fall for 1.4 points less return a year."
            ),
        ),
        Finding(
            source="docs/adr/0040-the-signal-search-is-answered.md",
            recorded=dt.date(2026, 11, 26),
            text=(
                "The search for a better swing strategy is closed: 145 registered trials, "
                "and none beat simply holding a random selection of stocks."
            ),
        ),
    ),
    standing=(
        "Validated: its settings are ones the swing horizon allows. That says nothing "
        "about whether it makes money, and it does not: it earns less than cash. The "
        "paper book runs it to prove the machinery works on real prices, not because "
        "it earned paper trading."
    ),
)

#: Every strategy the builder can define: a rule of this module's one shape.
#: The Retirement strategy is ``tradeit.strategy.retirement.STRATEGY``, because
#: its rule is a periodic draw and not a crossover; forcing it into
#: ``CrossoverEntry`` would need two averages it does not have.
LIBRARY: tuple[StrategyDefinition, ...] = (SWING_BASELINE,)
