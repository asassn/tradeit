"""There is one moving-average crossover rule, and every caller uses it.

Commit 35b10f7 (2026-09-18) taught the canonical rule in
``tradeit.backtesting.baselines`` to restate its stored history at each split,
and added ``rule.splits_on = data.splits_on`` to every caller. Three scripts
kept their own copy of the class, so for nine callers -- the nightly paper
book among them -- that line set an attribute nothing read, and a 2-for-1
inside the 200-session window went on reading as a 50% fall. Nothing failed,
because a copy that ignores an attribute raises nothing.

The invariant is therefore structural: **no module defines its own
``MovingAverageCross``**. A copy is how a fix reaches some callers and not
others. A second rule with different behaviour needs a different name, which
makes the difference visible where this one was not.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CANONICAL = REPO / "src" / "tradeit" / "backtesting" / "baselines.py"


def _definitions(name: str) -> list[Path]:
    found = []
    for root in ("src", "scripts", "ops"):
        for path in (REPO / root).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if any(isinstance(node, ast.ClassDef) and node.name == name for node in ast.walk(tree)):
                found.append(path)
    return found


def test_the_crossover_rule_is_defined_once() -> None:
    assert _definitions("MovingAverageCross") == [CANONICAL]


def test_the_paper_book_takes_the_rule_from_the_harness_that_imports_it() -> None:
    """The nightly book imports the rule from the primary harness, by name.

    Asserted on the source rather than by importing the scripts, which put
    ``src`` on ``sys.path`` and open databases at import in places.
    """
    harness = (REPO / "scripts" / "backtest_research01.py").read_text(encoding="utf-8")
    assert "from tradeit.backtesting.baselines import MovingAverageCross" in harness
    paper = (REPO / "scripts" / "paper_live_shape.py").read_text(encoding="utf-8")
    assert "from backtest_research01 import MovingAverageCross" in paper
    assert "rule.splits_on = data.splits_on" in paper
