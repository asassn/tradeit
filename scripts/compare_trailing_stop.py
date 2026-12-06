#!/usr/bin/env python
"""Compare the records re-run for the trailing-stop fix.

Registered in ``docs/prereg/RERUN_TRAILING_STOP_2026-12-05.md`` before any
re-run started. Reads each version of each record and prints the figures the
registration names, nothing else. It measures nothing itself: every number
comes from a stored run, a run's own CSV, or a run's printed line.

Versions:

* ``published`` -- what the documents and the Strategies screen state: the
  split-fix records of 2026-11-29 for R1-R3, the published R4 line, and the
  registered §38 and floor CSVs for L and F;
* ``notrail``   -- the code at ``9fbc473``, the commit before the fix, on
  today's corpus;
* ``trail``     -- the code at the fix (``c9e7d90``), on today's corpus.

``trail - notrail`` is the trail; ``notrail - published`` is everything else
that changed since each figure was measured.

In ``notrail``'s exit mix the ``trailing`` column holds breakeven exits under
the old label and ``breakeven`` is zero by construction (the label did not
exist). Only ``trail``'s ``trailing`` column counts stops that trailed.
"""

from __future__ import annotations

import argparse
import csv
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, "src")

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api.evidence_route import walkforward_payload
from tradeit.storage.tables import BacktestRun, BacktestTrade, OpportunityScore, Order

OUT = Path("/Users/ericsasson/Documents/TradeItData/out")
TAG = "2026-12-05"
VERSIONS = ("published", "notrail", "trail")


def _record(stem: str, version: str) -> Path:
    if version == "published":
        return OUT / f"{stem}_splitfix_2026-11-29.sqlite"
    return OUT / f"{stem}_{version}_{TAG}.sqlite"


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
        path = _record(stem, version)
        if not path.exists():
            print(f"  {version:<9} (no file)")
            continue
        with _session(path) as s:
            run = s.execute(select(BacktestRun)).scalar_one()
            trades = s.execute(select(func.count()).select_from(BacktestTrade)).scalar_one()
            scores = s.execute(select(func.count()).select_from(OpportunityScore)).scalar_one()
            orders = s.execute(select(func.count()).select_from(Order)).scalar_one()
            reasons = dict(
                s.execute(
                    select(BacktestTrade.exit_reason, func.count()).group_by(
                        BacktestTrade.exit_reason
                    )
                ).all()
            )
        sharpe = "      -" if run.sharpe is None else f"{run.sharpe:+7.3f}"
        print(
            f"  {version:<9} {_pct(run.total_return_pct)} {_pct(run.cagr)} "
            f"{_pct(run.max_drawdown_pct)} {sharpe} {trades:>7} {scores:>7} {orders:>7}"
        )
        mix = "  ".join(f"{k} {v}" for k, v in sorted(reasons.items()))
        print(f"  {'':<9} exits: {mix}")


def walkforward() -> None:
    print("\nR3  robustness record, 2003-2019: walk-forward windows (bar 0.5, ADR-0038)")
    print(
        f"  {'version':<9} {'windows':>7} {'resolved':>8} {'clear 0.5':>9} "
        f"{'ER < 0':>6} {'lost OOS':>8} {'mean ER':>8} {'median ER':>9}"
    )
    for version in VERSIONS:
        path = _record("robustness_record", version)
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
    print("  published 1.91% a year, Sharpe -0.020 (SPLIT_FIX_RERUN_2026-11-29.md)")
    for version in VERSIONS[1:]:
        log = OUT / f"rerun_{version}_{TAG}_R4.log"
        match = _BASELINE.search(log.read_text()) if log.exists() else None
        if match is None:
            print(f"  {version:<9} (no baseline line in {log.name})")
            continue
        trades, cagr, dd, sharpe = match.groups()
        print(f"  {version:<9} {cagr}% a year, Sharpe {sharpe}, max DD {dd}%, {trades} trades")


EXITS = ("stop_loss", "breakeven_stop", "trailing_stop", "partial_profit", "time_stop")


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open() as handle:
        return list(csv.DictReader(handle))


def ladder(window: str, title: str) -> None:
    print(f"\n{title}  (mean of 4 samples, base costs, recovery 1.0)")
    print(
        f"  {'version':<9} {'arm':<6} {'CAGR':>8} {'max DD':>8} {'Sharpe':>7} "
        + " ".join(f"{e.split('_')[0][:9]:>9}" for e in EXITS)
    )
    hold: dict[str, list[tuple[str, ...]]] = {}
    for version in VERSIONS:
        suffix = "" if version == "published" else f"_{version}_{TAG}"
        rows = [
            r
            for k in range(4)
            for r in _rows(OUT / f"stopladder_{window}_s{k}{suffix}.csv")
            if r["costs"] == "base" and r["recovery"] == "1.0"
        ]
        if not rows:
            print(f"  {version:<9} (no files)")
            continue
        for arm in ("ladder", "hold"):
            picked = [r for r in rows if r["arm"] == arm]

            def mean(key: str, picked: list[dict[str, str]] = picked) -> float:
                return statistics.mean(float(r.get(key) or 0) for r in picked)

            print(
                f"  {version:<9} {arm:<6} {mean('cagr'):>+8.2%} {mean('max_drawdown'):>8.2%} "
                f"{mean('sharpe'):>7.3f} " + " ".join(f"{mean(e):>9.1f}" for e in EXITS)
            )
            if arm == "hold" and version != "published":
                hold[version] = sorted(
                    (r["sample"], r["costs"], r["recovery"], r["cagr"], r["max_drawdown"])
                    for r in picked
                )
    if "notrail" in hold and "trail" in hold:
        same = hold["notrail"] == hold["trail"]
        print(f"  control: HOLD identical in notrail and trail -- {'YES' if same else 'NO'}")


def floor() -> None:
    print("\nF   measure_the_floor.py, 2020-2025 (mean of 4 samples, recovery 1.0)")
    for version in VERSIONS:
        suffix = "" if version == "published" else f"_{version}_{TAG}"
        rows = [
            r
            for k in range(4)
            for r in _rows(OUT / f"floor_results_s{k}{suffix}.csv")
            if r["recovery"] == "1.0"
        ]
        if not rows:
            print(f"  {version:<9} (no files)")
            continue
        for arm in sorted({r["arm"] for r in rows}):
            picked = [r for r in rows if r["arm"] == arm]
            cagr = statistics.mean(float(r["cagr"]) for r in picked)
            dd = statistics.mean(float(r["max_drawdown"]) for r in picked)
            print(f"  {version:<9} {arm:<20} CAGR {cagr:>+7.2%}  max DD {dd:>7.2%}")


def main() -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    decisions("decision_record", "R1  decision record, 2015-2016, 195 names")
    decisions("decision_record_2003_2019", "R2  decision record, 2003-2019, 195 names")
    walkforward()
    unarmed()
    ladder("primary", "L1  stop ladder against holding, 2010-2019")
    ladder("diagnostic", "L2  stop ladder against holding, 2020-2025")
    floor()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
