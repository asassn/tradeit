# Arming the three risk rules: what each did

**Measured 2026-12-08** under
[`prereg/ARM_RISK_RULES_2026-12-08.md`](prereg/ARM_RISK_RULES_2026-12-08.md),
pushed at `a8a5b0d` before any armed run started. Reproduce with
`scripts/measure_armed_rules.py --set S|L1|L2 [--samples n]`; per-run rows are
in `armed_rules_*_2026-12-08.csv` beside the record. **Not a trial**: the
ledger stays at 146, nothing is promoted, and the return figures are in
sample.

## The controls reproduced the published figures

| set | control CAGR | control worst fall | published (`trail`) |
|---|---|---|---|
| S, 2003-2019 | 4.15% | 25.06% | 4.15%, 25.06%, 1,432 trades |
| L1, 2010-2019 (mean of 4) | 3.86% | 12.42% | 3.86%, 12.42% |
| L2, 2020-2025 (mean of 4) | 8.16% | 13.76% | 8.16%, 13.76% |
| plain holding, L1 / L2 | 6.36% / 3.63% | 23.68% / 34.82% | identical |

So every difference below is the rule and nothing else.

## The figures

ΔCAGR and ΔDD are armed minus control, in percentage points; a negative ΔDD
is a smaller worst fall.

| rule | set | refusals | CAGR | worst fall | ΔCAGR | ΔDD |
|---|---|---|---|---|---|---|
| pyramid | S | 25 of 1,553 | 4.54% | 23.93% | +0.39 | −1.13 |
| | L1, L2 | 0 | unchanged | unchanged | 0 | 0 |
| daily loss | S | **1** of 1,537 | 4.18% | 24.52% | +0.03 | −0.54 |
| | L1, L2 | 0 | unchanged | unchanged | 0 | 0 |
| drawdown halt | S | 1,337 of 1,754, on 975 sessions | **0.42%** | 18.18% | **−3.74** | −6.88 |
| | L1 | 0 | unchanged | unchanged | 0 | 0 |
| | L2 | 945 of 1,174, all in sample 3 | 6.55% | 13.58% | **−1.61** | −0.18 |
| all three | S | | 0.54% | 16.96% | −3.61 | −8.10 |
| | L2 | | 6.55% | 13.58% | −1.61 | −0.18 |

## Read as registered

* **Pyramid — recommend arming** (rule 2). ΔDD ≤ 0 in all three sets and
  below zero in S, and it gave up no return to do it. It bound only in S,
  whose default config allows adds; the ladder arms never proposed an add at
  all (0 refusals with pyramiding disabled), so their figures cannot move.
* **Daily loss — recommend arming** (rule 2), on **thin evidence**: the whole
  effect is one refused entry in seventeen years. It met the criterion; it did
  not show it matters often.
* **Drawdown halt — recommend against** (rule 4). It cut the worst fall
  everywhere it bound, but in L2 it gave up 1.61 points a year to save 0.18 of
  fall, and in S it took the strategy from 4.15% to 0.42% a year. The cause is
  the one the registration named: with no new positions the account cannot
  climb back within 15% of its peak, so the halt sat engaged on 975 sessions
  of S and was still engaged at the end. That final stretch was 105
  proposal-sessions, **below the 252 registered as a lock-up**, so the verdict
  rests on rule 4, not on the lock-up clause. (The script prints `LOCKUP` for
  any halt still engaged at the end; the registered threshold is applied here.)
* **All three — no bad interaction** (worst fall never above the best single
  arm's); its figures are the halt's.

## What a better halt would be — not proposed here

A halt that lifts on something other than a recovery it prevents — after a
fixed number of sessions, or at reduced size rather than none — is the obvious
redesign. That is a new rule with a new threshold, so it would be its own
proposition and registration, not a change made because this one lost.

## Status

**Decided by the owner, 2026-12-08:** arm the two that passed, leave the
drawdown halt off (*"Switch on the two"*, the recommended option). Done in the
same commit as this note:

* `decide.runner.armed_rules` is the one definition, used by the paper book
  (`scripts/paper_live_shape.py`) and the plan (`build_cycle`), and both
  names are in `BEYOND_THE_ARCHIVE`. `base_rules` is unchanged, so the
  archive stays reproducible.
* The paper driver states the previous close as the session's open and keeps
  the running peak; a resumed book carries its recorded peak, bounded by the
  date it is read as of.
* A plan from a declared portfolio has no previous close, so the daily limit
  is left out there and reported absent rather than installed to refuse
  everything.
* The drawdown halt stays reported absent, with the reason it was declined.

The two rules together were not measured as a pair; each was measured alone.
