# The trailing stop, re-run: what moved, and by how much

**Measured 2026-12-05/06**, under the registration in
[`prereg/RERUN_TRAILING_STOP_2026-12-05.md`](prereg/RERUN_TRAILING_STOP_2026-12-05.md),
pushed at `c9e7d90` with the fix and before any re-run started. The fix itself
was approved by the owner on 2026-12-05
([`PROPOSAL_TRAILING_STOP_2026-12-05.md`](PROPOSAL_TRAILING_STOP_2026-12-05.md)).
Reproduce with `.venv/bin/python scripts/compare_trailing_stop.py`.

**Not a trial.** The ledger stays at 146 and the hurdle at 2.6610. Nothing is
promoted or re-graded, and — decided before measuring — the trail stays
whatever these numbers show.

## The figures

`published` is what the documents and screens stated. `notrail` is the code
before the fix (`9fbc473`) and `trail` the code with it (`c9e7d90`), both on
today's corpus. **`trail − notrail` is the trail.**

```
R1  decision record, 2015-2016, 195 names
  version     return     CAGR   max DD  Sharpe  trades
  published  +0.92%  +0.46%  +9.13%  -0.183     108
  notrail    +0.92%  +0.46%  +9.13%  -0.183     108
  trail      +6.85%  +3.38%  +9.13%  +0.224     113

R2  decision record, 2003-2019, 195 names
  published +89.13%  +3.82% +26.08%  +0.249    1376
  notrail   +89.13%  +3.82% +26.08%  +0.249    1376
  trail     +99.65%  +4.15% +25.06%  +0.285    1432

R3  walk-forward, 2003-2019 (bar 0.5, ADR-0038)
  version   windows resolved clear 0.5 ER < 0 lost OOS  mean ER median ER
  published      26       22        13      8        9     2.96      1.25
  notrail        26       22        13      8        9     2.96      1.25
  trail          26       23        13     10       10    38.69      1.76

R4  measure_unarmed_rules.py, 27 names, 2010-2019: the baseline arm
  published 1.91% a year, Sharpe -0.020
  notrail   1.91% a year, Sharpe -0.020, max DD 5.64%, 186 trades
  trail     1.86% a year, Sharpe -0.035, max DD 5.54%, 186 trades

L1  stop ladder against holding, 2010-2019 (mean of 4 samples, base costs, recovery 1.0)
  version   arm        CAGR   max DD  Sharpe   stop  breakeven  trailing  partial   time
  published ladder   +4.53%   13.17%   0.205  171.5        0.0      69.5    104.2  221.8
  notrail   ladder   +4.48%   13.15%   0.200  172.2        0.0      68.8    103.8  221.8
  trail     ladder   +3.86%   12.42%   0.136  172.2       43.5     104.0     96.8  143.8
  published hold     +6.43%   23.66%   0.295
  notrail   hold     +6.36%   23.68%   0.290
  trail     hold     +6.36%   23.68%   0.290      (identical to notrail: the control holds)

L2  stop ladder against holding, 2020-2025
  published ladder   +7.71%   16.97%   0.465  100.0        0.0      72.2     88.8  103.0
  notrail   ladder   +7.67%   17.03%   0.461  100.0        0.0      72.2     88.8  103.0
  trail     ladder   +8.16%   13.76%   0.539  100.0       37.5      91.0     83.0   46.8
  published hold     +3.67%   34.82%   0.129
  notrail   hold     +3.63%   34.82%   0.127
  trail     hold     +3.63%   34.82%   0.127      (identical to notrail: the control holds)

F   measure_the_floor.py, 2020-2025 (mean of 4 samples, recovery 1.0)
  version   arm                    CAGR    max DD
  published equal_weight          +7.74%   16.66%
  notrail   equal_weight          +7.74%   16.66%
  trail     equal_weight          +7.57%   12.36%
  published equal_weight_timed    +6.96%   15.53%
  notrail   equal_weight_timed    +6.96%   15.53%
  trail     equal_weight_timed    +6.54%   13.56%
  published buy_and_hold          -0.22%    7.00%
  notrail   buy_and_hold          -0.22%    7.00%
  trail     buy_and_hold          -0.66%    5.92%
  published buy_and_hold_timed    -0.83%    6.94%
  notrail   buy_and_hold_timed    -0.83%    6.94%
  trail     buy_and_hold_timed    -0.64%    5.86%
```

## What it says

**The comparison is clean.** `notrail` reproduces every published figure for
R1 to R4 and F to the digit, so nothing but the trail separates the two
versions on those. §38's L1 and L2 differ from their September figures by at
most 0.07 points a year, which is code that changed since September (market
impact charged under ADR-0028, among others), not the trail. The HOLD arms,
which close on the clock and which the trail cannot reach, are identical in
both versions, as the registration required.

**The trail does what §38 found the ladder does: it trades return for
drawdown, and which side wins depends on the decade.**

| | without the trail | with it | change |
|---|---|---|---|
| swing baseline, 2003-2019 | 3.82%, worst fall 26.1% | **4.15%**, 25.1% | +0.33 pp, −1.0 pp |
| swing baseline, 2015-2016 | 0.46% | **3.38%** | +2.92 pp |
| swing baseline, 27 names, 2010-2019 | 1.91% | **1.86%** | −0.05 pp |
| random selection through the ladder, 2010-2019 | 4.48%, 13.2% | **3.86%**, 12.4% | −0.62 pp, −0.7 pp |
| random selection through the ladder, 2020-2025 | 7.67%, 17.0% | **8.16%**, 13.8% | +0.49 pp, −3.3 pp |
| the floor (`equal_weight`), 2020-2025 | 7.74%, 16.7% | **7.57%**, 12.4% | −0.17 pp, −4.3 pp |

It helped where markets fell hard (2020-2025, with the 2020 crash and the 2022
bear market) and over the long 2003-2019 window that includes 2008, and cost
return in the steady rise of 2010-2019. Every row lowered or held the worst
fall. None of it is a verdict: in sample, unregistered, one universe per row.

**The walk-forward reading got slightly worse.** 13 of 23 resolved windows
clear 0.5 (57%), against 13 of 22 (59%); windows that made money in sample and
lost it out of sample rose from 8 to 10. The mean `edge_retained` jumped to
38.69 because one more window became resolvable with an in-sample CAGR near
zero — the denominator artefact ADR-0038 describes, which is why the count is
what is read.

**What the trail changed in the exits.** In `notrail` the "trailing" column
is breakeven exits under the old label (§38's "about 70"). With the trail, a
random selection through the ladder over 2010-2019 leaves on 43.5 breakeven
stops and 104 real trailing stops per sample, and its 63-session time stops
fall from 222 to 144: the trail now closes positions the clock used to.

## What changes, and what does not

* **The Strategies screen** now states 1.86%, 4.15% with a worst fall of 25%,
  8.16% for a random selection through the same stops, and 13 of 23 windows,
  with the superseded figures named in the caveat.
* **The two numbers any swing strategy must beat** (§38) are now **3.86%**
  (2010-2019) and **8.16%** (2020-2025) through the ladder, against **6.36%**
  and **3.63%** held to the clock. Beat the better of the two in its window.
* **The floor** (`THE_FLOOR_2026-11-22.md`) is now **7.57% a year with a
  worst fall of 12.4%**, from 7.74% and 16.7%: the same trade again, small on
  return and large on drawdown. It is still thirteen names chosen by a
  tie-break, not a diversified benchmark (`BREADTH_2026-11-24.md`).
* **The paper book** trails from its next session. The nightly run of
  5 December started while the fix was being written, and drove no session
  (the 5 December prices had not arrived), so nothing the book holds was
  decided on code between the two versions.
* **Unchanged**: §38's verdict (*inconclusive*), the ledger, the hurdle,
  ADR-0040, every threshold and every exit setting.

## The exposure that is not re-run

Every trial on the ledger whose exits were the default ladder ran a ladder
with no trail, and they are not re-run (ADR-0040; the registration says why).
On the evidence above the trail moves a portfolio's return by about half a
point a year in either direction, and its worst fall by up to three points —
small beside the margins by which those trials failed, but not zero, and not
measured trial by trial.

## Files

New records sit beside the originals, which are untouched, in
`TradeItData/out`: `decision_record_{notrail,trail}_2026-12-05.sqlite`,
`decision_record_2003_2019_{notrail,trail}_2026-12-05.sqlite`,
`robustness_record_{notrail,trail}_2026-12-05.sqlite`,
`stopladder_{primary,diagnostic}_s{0..3}_{notrail,trail}_2026-12-05.csv`,
`floor_results_s{0..3}_{notrail,trail}_2026-12-05.csv`, and each run's log as
`rerun_{notrail,trail}_2026-12-05_*.log`. The runbook's dashboard command now
opens the `trail` 2003-2019 record.
