#!/usr/bin/env python
"""Compare the records re-run for the crossover split fix.

Registered in ``docs/prereg/RERUN_SPLIT_FIX_2026-11-29.md`` before any re-run
started. Reads each version of each record and prints the figures the
registration names, nothing else. It measures nothing itself: every number
comes from a stored run (R1-R3) or a run's own printed line (R4).

Four versions, where they exist:

* ``recorded`` -- the original file, untouched;
* ``octcode``  -- the October code (``0a130a0``) on today's corpus, which
  separates a changed corpus from changed code;
* ``oldrule``  -- the code at ``f67f10c~1``, the last with the unfixed copy;
* ``splitfix`` -- the code at ``HEAD``.

``splitfix - oldrule`` is the fix; ``oldrule - octcode`` is the code that
changed between October and the fix; ``octcode - recorded`` is the corpus.

``ER < 0`` is the screen's own count of resolved windows that made money in
sample and lost it out of sample -- the "8 losing" of ADR-0038. ``lost OOS``
counts every window whose out-of-sample CAGR is negative, unresolved ones
included, so it is the larger.

Walk-forward figures come from ``walkforward_payload`` -- the function the
Walk-forward screen calls -- so the table and the screen cannot disagree.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, "src")

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api.evidence_route import walkforward_payload
from tradeit.storage.tables import BacktestRun, BacktestTrade, OpportunityScore, Order

OUT = Path("/Users/ericsasson/Documents/TradeItData/out")
TAG = "2026-11-29"
VERSIONS = ("recorded", "octcode", "oldrule", "splitfix")


def _path(stem: str, version: str) -> Path:
    return OUT / (f"{stem}.sqlite" if version == "recorded" else f"{stem}_{version}_{TAG}.sqlite")


def _session(path: Path) -> Session:
    return sessionmaker(bind=create_engine(f"sqlite:///{path}", future=True))()


def _pct(value: float | None) -> str:
    return "      -" if value is None else f"{value:+7.2%}"


def decisions(stem: str, title: str) -> None:
    print(f"\n{title}")
    print(
        f"  {'version':<9} {'return':>8} {'CAGR':>8} {'max DD':>8} {'Sharpe':>7} "
        f"{'trades':>7} {'scores':>7} {'orders':>7}"
    )
    for version in VERSIONS:
        path = _path(stem, version)
        if not path.exists():
            print(f"  {version:<9} (no file)")
            continue
        with _session(path) as s:
            run = s.execute(select(BacktestRun)).scalar_one()
            trades = s.execute(select(func.count()).select_from(BacktestTrade)).scalar_one()
            scores = s.execute(select(func.count()).select_from(OpportunityScore)).scalar_one()
            orders = s.execute(select(func.count()).select_from(Order)).scalar_one()
        sharpe = "      -" if run.sharpe is None else f"{run.sharpe:+7.3f}"
        print(
            f"  {version:<9} {_pct(run.total_return_pct)} {_pct(run.cagr)} "
            f"{_pct(run.max_drawdown_pct)} {sharpe} {trades:>7} {scores:>7} {orders:>7}"
        )


def walkforward() -> None:
    print("\nR3  robustness record, 2003-2019: walk-forward windows (bar 0.5, ADR-0038)")
    print(
        f"  {'version':<9} {'windows':>7} {'resolved':>8} {'clear 0.5':>9} "
        f"{'ER < 0':>6} {'lost OOS':>8} {'mean ER':>8} {'median ER':>9}"
    )
    for version in VERSIONS:
        path = _path("robustness_record", version)
        if not path.exists():
            print(f"  {version:<9} (no file)")
            continue
        with _session(path) as s:
            wf = walkforward_payload(s)
        lost = sum(1 for w in wf["windows"] if (w["out_of_sample"]["cagr"] or 0) < 0)
        mean, median = wf["mean_edge_retained"], wf["median_edge_retained"]
        print(
            f"  {version:<9} {wf['window_count']:>7} {wf['resolved_count']:>8} "
            f"{wf['windows_clearing_bar']:>9} {wf['windows_negative']:>6} {lost:>8} "
            f"{'-' if mean is None else f'{mean:.2f}':>8} "
            f"{'-' if median is None else f'{median:.2f}':>9}"
        )


_BASELINE = re.compile(
    r"none \(the archive's set\)\s+(\d+) trades\s+CAGR\s+(-?[\d.]+)%\s+maxDD\s+([\d.]+)%"
    r"\s+Sharpe\s+(-?[\d.]+)"
)


def unarmed() -> None:
    print("\nR4  measure_unarmed_rules.py, 27 names, 2010-2019: the baseline arm")
    print("  recorded  1.70% a year, Sharpe -0.087 (RESEARCH_FRONTIER_2026-11-21.md)")
    for version in VERSIONS[2:]:
        log = OUT / f"rerun_{version}_{TAG}_R4.log"
        match = _BASELINE.search(log.read_text()) if log.exists() else None
        if match is None:
            print(f"  {version:<9} (no baseline line in {log.name})")
            continue
        trades, cagr, dd, sharpe = match.groups()
        print(f"  {version:<9} {cagr}% a year, Sharpe {sharpe}, max DD {dd}%, {trades} trades")


def main() -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    decisions("decision_record", "R1  decision record, 2015-2016, 195 names")
    decisions("decision_record_2003_2019", "R2  decision record, 2003-2019, 195 names")
    walkforward()
    unarmed()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
