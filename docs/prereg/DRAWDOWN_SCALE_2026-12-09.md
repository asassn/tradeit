# Smaller trades after a fall, instead of none

Committed and pushed **before any run of the rule below was started**, so what
is compared and how it is read cannot be chosen after seeing it. Asked for by
the owner on 2026-12-09 (*"ok proceed to test"*), after asking whether a pause
after a big drop is something a portfolio manager would want. The decision to
switch it on stays the owner's: installing a rule changes what a backtest
measures (CLAUDE.md).

**Not a trial.** No return hypothesis is registered, the ledger stays at 146,
the hurdle where it stands, and nothing is promoted. The question is ADR-0042's:
what the rule does to the worst fall and to the return.

## Why this rule

`DrawdownHaltRule` — no new position at 15% below the peak — failed on
2026-12-08 (`ARM_RISK_RULES_RESULTS_2026-12-08.md`): in S it cut the return
from 4.15% to 0.42% a year, halting on 975 sessions, because a book that stops
buying has little way to climb back within 15% of its high, so the halt rarely
lifts. The owner declined it.

Professional practice, as widely reported of multi-manager funds, is to **cut a
manager's size** after a loss (around 5%) rather than stop them, and to restore
it as they recover; drawdown-constrained portfolios in the academic literature
likewise scale exposure smoothly. `DrawdownScaleRule` is that shape.

## The rule — one specification, fixed now

`DrawdownScaleRule` (`src/tradeit/risk/contextual.py`), measured from the
running peak the engine already supplies:

| drawdown below the running peak | new position size |
|---|---|
| ≤ 5% | 100% of what the sizer proposed |
| 5% to 10% | falls in a straight line from 100% to 50% |
| ≥ 10% | 50% |

It applies to every buy proposal (new positions and adds). It never touches an
open position or a stop. It refuses only when the peak is unknown. The floor is
above zero, so **it cannot strand the book in cash** — the defect that sank
the halt. Full size returns by itself as the drawdown shrinks.

**Why these values.** 5% is the reported point at which a professional desk
first cuts size; 10% puts the deepest cut inside every set's control drawdown
(12.4% to 25.1%), so the rule is exercised in all three rather than in one;
half size is the reported size of that first cut. They were chosen from that
reasoning and from the controls' published worst falls only — no run of the
rule was made. **No value is varied, and none will be after this is read.** A
different value would be a separate proposition, and it could not be judged on
these three sets, which this reading will already have seen.

## What is run — `scripts/measure_armed_rules.py --tag 2026-12-09`

The same sets as 2026-12-08, each reproducing its published control first:

| set | what | control |
|---|---|---|
| **S** | the swing baseline, 195 names, 2003-2019 | 4.15%/yr, worst fall 25.06%, 1,432 trades |
| **L1** | §38's ladder arm, samples 0-3, 2010-2019 | the `trail` rows of L1 (mean 3.86%, 12.42%) |
| **L2** | the same, 2020-2025 | the `trail` rows of L2 (mean 8.16%, 13.76%) |

Arms in each: `control` (no extra rule), **`armed`** (pyramid + daily loss —
what the paper book runs today since the owner's decision of 2026-12-08),
**`armed_scale`** (those plus the scale), and `drawdown_scale` alone. L1 and L2
also run the unarmed HOLD arm per sample: the plain holding ADR-0042 sets every
result beside. **Checked before registering, control only:** L2 sample 0 gave
9.53% / 12.79% and hold 8.13% / 30.42%, the published rows exactly. No arm
containing the new rule has been run.

Recorded per run: CAGR, worst fall, Sharpe, trades, and per rule how many
proposals it saw, refused and **shrank**.

## How it is read — decided now

The comparison that decides is **`armed_scale` against `armed`**: the change
the owner would actually be approving. In each of **S**, **L1** (mean of 4) and
**L2** (mean of 4): ΔDD = worst fall change, ΔCAGR = return change, in
percentage points. The rules are 2026-12-08's, unchanged:

1. **Never bound** — no proposal shrunk in any run: reported as untested.
   Recommendation: arm it, as costing nothing measured — stated plainly as
   untested rather than proven.
2. **Recommend arming** when ΔDD ≤ 0 in all three sets, ΔDD < 0 in at least
   one, and in every set the return given up is no larger than the fall saved
   (ΔCAGR ≥ ΔDD).
3. **Recommend against** when ΔDD > 0 in any set — a safety rule that deepens
   the worst fall anywhere is not one.
4. **Otherwise the trade is stated and the default is against**: a smaller
   fall bought with more return than it saves loses the "market's return" half
   of ADR-0042's target.

`drawdown_scale` alone against `control` is reported beside it as a check that
the result is the rule's and not an interaction; if the two comparisons
disagree in sign on ΔDD in any set, that is reported. Each armed result is also
set beside HOLD in L1 and L2.

**A refusal is a defect, not a finding.** The engine always supplies a peak,
so the rule should refuse nothing. Any refusal in any run is reported and the
rule is not recommended until it is explained.

## What follows from the owner's decision, not from this

If the owner approves: the rule joins `armed_rules` in `decide/runner.py` (the
paper book and the plan, which already carry the running peak), and the
Strategies screen says it is armed. `base_rules` stays frozen, so the archive
remains reproducible. Nothing here re-grades a trial or authorises live
trading.
