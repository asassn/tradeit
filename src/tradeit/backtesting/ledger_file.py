"""The trial ledger as a file: the count every result is charged against.

ADR-0041 decision 3. ``docs/research/trials.jsonl`` is append-only, one line
per trial and one seed line for the 146 counted before it existed. Each line
covers ``first`` to ``last`` -- a single trial has both equal -- and the lines
must run on without a gap or an overlap, so the total is the last line's
``last`` and nothing can be counted twice or skipped.

``SIGNAL_SCOREBOARD.md`` keeps the narrative and still writes *"Ledger: N →
M trials"* at each result; ``tests/unit/test_trial_ledger_file.py`` fails
when the file and the scoreboard's latest count disagree, so neither moves
without the other.

The hurdle is :func:`expected_max_of_normals` at the count, on the normal
scale, which is the figure the scoreboard quotes (|t| > 2.6610 at 146).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tradeit.backtesting.overfitting import expected_max_of_normals

__all__ = ["DEFAULT_LEDGER", "LedgerLine", "TrialCost", "read_ledger", "trial_cost"]

DEFAULT_LEDGER = Path(__file__).resolve().parents[3] / "docs" / "research" / "trials.jsonl"


@dataclass(frozen=True)
class LedgerLine:
    first: int
    last: int
    kind: str
    recorded: str
    source: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class TrialCost:
    """What the next trial costs, from the file as it stands."""

    recorded: int
    next_trial: int
    hurdle_now: float
    hurdle_next: float
    source: str


def read_ledger(path: Path = DEFAULT_LEDGER) -> tuple[LedgerLine, ...]:
    """Every line, checked to run on from 1 without a gap or an overlap."""
    lines: list[LedgerLine] = []
    expected = 1
    for number, text in enumerate(path.read_text().splitlines(), start=1):
        if not text.strip():
            continue
        raw = json.loads(text)
        line = LedgerLine(
            first=int(raw["first"]),
            last=int(raw["last"]),
            kind=str(raw["kind"]),
            recorded=str(raw["recorded"]),
            source=str(raw["source"]),
            raw=raw,
        )
        if line.first != expected or line.last < line.first:
            raise ValueError(
                f"{path.name} line {number} covers trials {line.first}-{line.last}; "
                f"the next trial is {expected}"
            )
        expected = line.last + 1
        lines.append(line)
    if not lines:
        raise ValueError(f"{path.name} records no trial, not even the seed")
    return tuple(lines)


def trial_cost(path: Path = DEFAULT_LEDGER) -> TrialCost:
    lines = read_ledger(path)
    count = lines[-1].last
    return TrialCost(
        recorded=count,
        next_trial=count + 1,
        hurdle_now=expected_max_of_normals(count),
        hurdle_next=expected_max_of_normals(count + 1),
        source=lines[-1].source,
    )
