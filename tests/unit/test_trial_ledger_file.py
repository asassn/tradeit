"""The trial ledger file (ADR-0041 decisions 3 and 4).

Pinned: the file's count is the scoreboard's latest "Ledger: N → M", so the
two move together or CI fails; the lines run on from 1 without a gap or an
overlap; the cost shown is the hurdle at the next trial's number; and a
trial's identity includes its rule, so two rules under the same engine
settings are two trials while a renamed copy is not a new one.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import pytest

from tradeit.backtesting.base import BacktestSpec
from tradeit.backtesting.ledger_file import DEFAULT_LEDGER, read_ledger, trial_cost
from tradeit.backtesting.overfitting import expected_max_of_normals, rule_trial_key, trial_key
from tradeit.strategy.library import SWING_BASELINE, CrossoverEntry

SCOREBOARD = Path(__file__).resolve().parents[2] / "docs" / "SIGNAL_SCOREBOARD.md"


def test_the_file_counts_what_the_scoreboard_last_counted() -> None:
    counts = [int(m) for m in re.findall(r"\*\*Ledger: \d+ → (\d+) trials", SCOREBOARD.read_text())]
    assert counts, "the scoreboard no longer writes 'Ledger: N → M trials'; update this reader"
    assert read_ledger()[-1].last == counts[-1] == max(counts)


def test_the_cost_is_the_hurdle_at_the_next_trial() -> None:
    cost = trial_cost()
    assert cost.next_trial == cost.recorded + 1
    assert cost.hurdle_next == expected_max_of_normals(cost.next_trial)
    # The scoreboard's own figure at 146.
    assert round(expected_max_of_normals(146), 4) == 2.6610


def test_lines_must_run_on_without_a_gap_or_overlap(tmp_path: Path) -> None:
    seed = DEFAULT_LEDGER.read_text().strip()
    path = tmp_path / "trials.jsonl"
    path.write_text(
        seed + '\n{"first": 148, "last": 148, "kind": "x", "recorded": "", "source": ""}\n'
    )
    with pytest.raises(ValueError, match="the next trial is 147"):
        read_ledger(path)
    path.write_text(
        seed + '\n{"first": 146, "last": 146, "kind": "x", "recorded": "", "source": ""}\n'
    )
    with pytest.raises(ValueError, match="the next trial is 147"):
        read_ledger(path)
    path.write_text("")
    with pytest.raises(ValueError, match="not even the seed"):
        read_ledger(path)


def _spec() -> BacktestSpec:
    return BacktestSpec(
        name="a",
        start=dt.date(2010, 1, 1),
        end=dt.date(2019, 12, 31),
        universe="u",
        initial_capital=Decimal(100_000),
        strategy_config_digest=SWING_BASELINE.engine_config().digest,
        cost_model="c",
        fill_model="f",
    )


def test_two_rules_under_one_engine_setting_are_two_trials() -> None:
    other = dataclasses.replace(SWING_BASELINE, entry=CrossoverEntry(fast=20, slow=100))
    spec = _spec()
    # The defect: a script's spec carries the engine settings' digest, which is
    # the same for both rules, so the old key cannot tell them apart.
    assert other.engine_config().digest == spec.strategy_config_digest
    assert other.digest != SWING_BASELINE.digest
    assert trial_key(spec) == trial_key(
        dataclasses.replace(spec, strategy_config_digest=other.engine_config().digest)
    )
    assert rule_trial_key(spec, SWING_BASELINE.rule_parameters()) != rule_trial_key(
        spec, other.rule_parameters()
    )


def test_a_renamed_copy_is_not_a_new_trial() -> None:
    renamed = dataclasses.replace(SWING_BASELINE, name="something_else")
    assert renamed.digest != SWING_BASELINE.digest
    assert rule_trial_key(_spec(), renamed.rule_parameters()) == rule_trial_key(
        _spec(), SWING_BASELINE.rule_parameters()
    )
    with pytest.raises(ValueError, match="excludes its name"):
        rule_trial_key(_spec(), SWING_BASELINE.parameters())
