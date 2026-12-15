"""The strategy library: one definition per strategy, and a stage it earned.

Pinned: the digest covers the rule's own parameters (the gap that made the
library necessary); the rule is built from the definition; a recorded
promotion is replayed through the lifecycle's rules, so an uncited or skipping
one cannot sit in the file; every finding cites a document that exists; and
each horizon is either served by a strategy or says why not -- never both,
never neither.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from tradeit.portfolio.mandate import Mandate
from tradeit.strategy import retirement
from tradeit.strategy.library import (
    LIBRARY,
    SWING_BASELINE,
    UNSERVED_HORIZONS,
    CrossoverEntry,
)
from tradeit.strategy.lifecycle import (
    IllegalTransition,
    PromotionWithoutEvidence,
    StrategyState,
)

REPO = Path(__file__).resolve().parents[2]
WHEN = dt.datetime(2026, 11, 28, tzinfo=dt.UTC)


def test_the_digest_covers_the_rule_not_only_the_engine_settings() -> None:
    """``StrategyConfig``'s digest never covered the 50/200/8% rule."""
    base = SWING_BASELINE.digest
    assert dataclasses.replace(SWING_BASELINE, entry=CrossoverEntry(20, 200)).digest != base
    assert dataclasses.replace(SWING_BASELINE, stop_pct=Decimal("0.10")).digest != base
    assert dataclasses.replace(SWING_BASELINE, title="renamed").digest == base


def test_the_rule_is_built_from_the_definition() -> None:
    rule = SWING_BASELINE.rule()
    assert (rule.fast, rule.slow, rule.stop_pct) == (50, 200, Decimal("0.08"))
    assert rule.splits_on is None  # the caller's to set; the rule refuses to run without it


def test_the_baseline_stands_where_its_record_puts_it() -> None:
    """One promotion is recorded, to VALIDATED (2026-12-02), and the paper book
    running it lifts it no further: the stage is the record replayed."""
    version = SWING_BASELINE.version()
    assert version.state is StrategyState.VALIDATED
    assert [(e.frm, e.to) for e in version.history] == [
        (StrategyState.DRAFT, StrategyState.VALIDATED)
    ]


def test_a_recorded_validation_still_holds_for_the_definition_it_names() -> None:
    """A VALIDATED row is a claim about one definition: that it passes the first
    gate. If the definition changes or stops passing, the row must not survive
    it, so the gate is re-run here and the citation must name this digest."""
    from tradeit.strategy.validate import validate

    for defn in LIBRARY:
        for to, citation, _ in defn.promotions:
            if to is StrategyState.VALIDATED:
                assert validate(defn.engine_config(), defn.mandate).valid, defn.name
                assert defn.digest[:8] in citation, defn.name


def test_a_recorded_promotion_obeys_the_lifecycle() -> None:
    cited = dataclasses.replace(
        SWING_BASELINE, promotions=((StrategyState.VALIDATED, "validate: no findings", WHEN),)
    )
    assert cited.version().state is StrategyState.VALIDATED
    uncited = dataclasses.replace(SWING_BASELINE, promotions=((StrategyState.VALIDATED, "", WHEN),))
    with pytest.raises(PromotionWithoutEvidence):
        uncited.version()
    skipping = dataclasses.replace(
        SWING_BASELINE, promotions=((StrategyState.PAPER_TRADING, "it runs on paper", WHEN),)
    )
    with pytest.raises(IllegalTransition):
        skipping.version()


def test_every_finding_cites_a_document_that_exists() -> None:
    for defn in LIBRARY:
        for finding in defn.findings:
            assert (REPO / finding.source).is_file(), finding.source


def test_names_are_unique() -> None:
    names = [d.name for d in LIBRARY]
    assert len(names) == len(set(names))


def test_every_horizon_is_served_or_says_why_not_and_never_both() -> None:
    # The Retirement strategy is defined beside its constants, not in LIBRARY,
    # whose definitions are all crossovers.
    served = {d.mandate for d in LIBRARY} | {retirement.STRATEGY.mandate}
    unserved = set(UNSERVED_HORIZONS)
    assert not served & unserved
    assert served | unserved == set(Mandate)


def test_version_2_differs_from_version_1_only_in_the_4h_timeframe() -> None:
    """Approved 2026-11-29: the 4-hour timeframe the swing mandate does not
    admit was removed. Pinned so nothing else rides along under the same
    approval: the engine settings equal the defaults but for that one field,
    and the new version names the one it replaced."""
    from tradeit.strategy.config import StrategyConfig
    from tradeit.strategy.validate import validate

    ours = SWING_BASELINE.engine_config().model_dump()
    default = StrategyConfig(name=SWING_BASELINE.engine_config_name).model_dump()
    assert ours["timeframes"].pop("intraday_enabled") == ("15m", "1h")
    assert default["timeframes"].pop("intraday_enabled") == ("15m", "1h", "4h")
    assert ours == default

    version = SWING_BASELINE.version()
    assert version.version == 2
    assert (
        version.parent_digest == dataclasses.replace(SWING_BASELINE, intraday_enabled=None).digest
    )
    assert validate(SWING_BASELINE.engine_config(), SWING_BASELINE.mandate).valid
