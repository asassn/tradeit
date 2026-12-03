#!/usr/bin/env python
"""Grade trial 146 from the CSVs `trial_short_volatile.py` wrote.

The five criteria of `docs/prereg/SHORT_VOLATILE_2026-12-03.md`, and nothing
else. This file measures nothing: it reads the recorded results and equity
curves and applies the registration. Committed and pushed before the first
registered run, so no criterion here can have been shaped by a result.

Exit code 0 on a PASS, 1 on a FAIL, 2 when the record is incomplete -- an
incomplete record is not graded, because a verdict on three samples is a
different trial.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import sys
from collections import defaultdict
from decimal import Decimal

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")

from trial_short_volatile import CAPITAL, END, OUT, RISK_FREE, START

from tradeit.backtesting.overfitting import small_sample_hurdle

TRIALS = 146
BLOCKS = 20
HURDLE = small_sample_hurdle(TRIALS, BLOCKS)
SAMPLES = range(4)


def blocks() -> list[tuple[dt.date, dt.date]]:
    """Twenty six-month calendar blocks, 2010-H1 .. 2019-H2."""
    out = []
    for year in range(START.year, END.year + 1):
        out.append((dt.date(year, 1, 1), dt.date(year, 6, 30)))
        out.append((dt.date(year, 7, 1), dt.date(year, 12, 31)))
    assert len(out) == BLOCKS
    return out


def block_returns(curve: list[tuple[dt.date, Decimal]]) -> list[float]:
    """Equity at each block's last session over equity at the last session
    before it (the starting capital for the first), less one."""
    out = []
    for first, last in blocks():
        inside = [e for d, e in curve if first <= d <= last]
        before = [e for d, e in curve if d < first]
        if not inside:
            raise ValueError(f"no session recorded in the block {first}..{last}")
        opening = before[-1] if before else CAPITAL
        out.append(float(inside[-1] / opening - 1))
    return out


def t_stat(values: list[float]) -> tuple[float, float]:
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    return mean, (mean / (sd / math.sqrt(n)) if sd > 0 else float("inf"))


def main() -> int:
    results: dict[tuple[int, str, str], dict[str, str]] = {}
    curves: dict[tuple[int, str, str], list[tuple[dt.date, Decimal]]] = defaultdict(list)
    for sample in SAMPLES:
        res = OUT / f"trial146_results_s{sample}.csv"
        cur = OUT / f"trial146_curves_s{sample}.csv"
        if not (res.exists() and cur.exists()):
            print(f"INCOMPLETE: {res.name} or {cur.name} is missing; not graded")
            return 2
        with res.open() as handle:
            for row in csv.DictReader(handle):
                results[(int(row["sample"]), row["arm"], row["costs"])] = row
        with cur.open() as handle:
            for row in csv.DictReader(handle):
                key = (int(row["sample"]), row["arm"], row["costs"])
                curves[key].append((dt.date.fromisoformat(row["date"]), Decimal(row["equity"])))
    expected = {(s, a, c) for s in SAMPLES for a in ("hot", "random") for c in ("base", "stress")}
    if set(results) != expected or set(curves) != expected:
        print("INCOMPLETE: the record does not hold exactly the sixteen registered runs")
        return 2

    def cagr(sample: int, arm: str, costs: str) -> float:
        return float(results[(sample, arm, costs)]["cagr"])

    print("TRIAL 146 -- a short book of the most volatile stocks, 2010-2019")
    print(f"hurdle: small_sample_hurdle({TRIALS}, {BLOCKS}) = {HURDLE:.4f}\n")
    print(
        f"  {'sample':<7}{'costs':<8}{'HOT CAGR':>10}{'RANDOM':>10}{'HOT maxDD':>11}"
        f"{'HOT trades':>11}{'worst HOT':>11}{'borrow+costs':>14}"
    )
    for costs in ("base", "stress"):
        for s in SAMPLES:
            hot = results[(s, "hot", costs)]
            print(
                f"  {s:<7}{costs:<8}{cagr(s, 'hot', costs):>10.2%}{cagr(s, 'random', costs):>10.2%}"
                f"{float(hot['max_drawdown']):>11.2%}{int(hot['trades']):>11,}"
                f"{float(hot['worst_trade_return']):>11.1%}{float(hot['total_costs']):>14,.0f}"
            )

    # The block observation: mean of HOT's four sample returns less RANDOM's.
    per_arm = {
        arm: [block_returns(sorted(curves[(s, arm, "base")])) for s in SAMPLES]
        for arm in ("hot", "random")
    }
    diffs = [
        sum(per_arm["hot"][s][b] for s in SAMPLES) / 4
        - sum(per_arm["random"][s][b] for s in SAMPLES) / 4
        for b in range(BLOCKS)
    ]
    mean, t = t_stat(diffs)
    first, _ = t_stat(diffs[:10])
    second, _ = t_stat(diffs[10:])

    print("\n  block (HOT - RANDOM), base costs:")
    for (start, _), d in zip(blocks(), diffs, strict=True):
        half = "H1" if start.month == 1 else "H2"
        print(f"    {start.year}-{half}  {d:+.4f}")

    c1 = mean > 0 and abs(t) > HURDLE
    c2 = all(cagr(s, "hot", "base") > cagr(s, "random", "base") for s in SAMPLES)
    c3_count = sum(cagr(s, "hot", "base") > RISK_FREE for s in SAMPLES)
    c3 = c3_count >= 3
    weaker, stronger = sorted((abs(first), abs(second)))
    c4 = first > 0 and second > 0 and weaker >= stronger / 3
    stress_beats = all(cagr(s, "hot", "stress") > cagr(s, "random", "stress") for s in SAMPLES)
    stress_cash = sum(cagr(s, "hot", "stress") > RISK_FREE for s in SAMPLES)
    c5 = stress_beats and stress_cash >= 3

    print("\nCRITERIA")
    print(
        f"  1 primary: mean block diff {mean:+.4f}, t {t:+.3f} vs {HURDLE:.4f} "
        f"-> {'PASS' if c1 else 'FAIL'}"
    )
    print(
        f"  2 HOT beats RANDOM in every sample: "
        f"{sum(cagr(s, 'hot', 'base') > cagr(s, 'random', 'base') for s in SAMPLES)} of 4 "
        f"-> {'PASS' if c2 else 'FAIL'}"
    )
    print(f"  3 HOT beats {RISK_FREE:.0%} cash: {c3_count} of 4 -> {'PASS' if c3 else 'FAIL'}")
    print(f"  4 halves: 2010-14 {first:+.4f}, 2015-19 {second:+.4f} -> {'PASS' if c4 else 'FAIL'}")
    print(
        f"  5 stress: beats RANDOM {'4 of 4' if stress_beats else 'not in all four'}, "
        f"beats cash {stress_cash} of 4 -> {'PASS' if c5 else 'FAIL'}"
    )
    passed = c1 and c2 and c3 and c4 and c5
    print(f"\nVERDICT: {'PASS' if passed else 'FAIL'}  (ledger 145 -> 146)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
