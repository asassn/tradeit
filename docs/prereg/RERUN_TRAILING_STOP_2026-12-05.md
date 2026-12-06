# Re-running what ran without a trailing stop

Committed and pushed **before any of the re-runs below was started**, so what
is compared, and how a difference is read, cannot be chosen after seeing it.
Authorised by the owner on 2026-12-05 ("Yes, approve it"), approving
[`PROPOSAL_TRAILING_STOP_2026-12-05.md`](../PROPOSAL_TRAILING_STOP_2026-12-05.md).

**Not a trial.** No hypothesis is registered, the trial ledger stays at 146
and the hurdle at 2.6610, and nothing here decides whether any strategy is
promoted. It corrects records that were computed on an engine whose stop
ladder never trailed, and says by how much they move — the same footing as
§39 (`SIGNAL_SCOREBOARD.md`) after `485a613`, and as
[`RERUN_SPLIT_FIX_2026-11-29.md`](RERUN_SPLIT_FIX_2026-11-29.md).

**Decided before measuring, and not reversed by the measurement:** the trail
stays whatever these numbers show. Turning it off, or changing 1.5R or 3 ATR
because a re-run looked better or worse, would be choosing exit parameters by
their results, which is a registered trial under ADR-0040 with its own case
for new information.

## The defect

Until the commit that lands this fix, no caller gave `StopLadder` an ATR, so
its trailing rung — from 1.5R, three ATRs below the high since entry — never
engaged in any backtest, in the paper book or in the plan. The backtest path
differs between the two versions below in that alone: the engine passes the
ATR from `AtrTracker`, and an exit at the breakeven stop is labelled
`breakeven_stop` instead of `trailing_stop`. The other changes in the commit
are the paper driver's high since entry, which the engine already followed,
the plan's stop contexts and the scripts' output names, none of which is on
a backtest's path.

## Two versions, on today's corpus

* **`notrail`** — the code at `9fbc473`, the commit before the fix, from a
  separate worktree. Its two stop-ladder scripts get the same `--tag`
  argument as `HEAD`, which changes the name of the file they write and
  nothing else, so the registered originals are never overwritten.
* **`trail`** — the code at the fix.

**`trail − notrail` is the effect of the trail**, because the corpus is the
same file and the engine differs only in the trail. The published figures
are listed beside them. A gap between `notrail` and a published figure is
everything else that changed since that figure was measured, and is reported
as that, not folded into the trail.

## What is re-run

| | script | window | names | published |
|---|---|---|---|---|
| R1 | `record_decisions.py` | 2015-01-02 → 2016-12-30 | `scripts/universes/sic_coverage_195.txt` | +0.46%/yr (split fix) |
| R2 | `record_decisions.py` | 2003-01-02 → 2019-12-31 | the same 195 | 3.82%/yr, worst fall 26.08% |
| R3 | `record_robustness.py` | 2003-2019, 26 windows + Monte Carlo | the same 195 | 13 of 22 resolved windows clear 0.5 |
| R4 | `measure_unarmed_rules.py` | 2010-01-04 → 2019-12-31 | its own 27 | 1.91%/yr, Sharpe −0.020 |
| L1 | `backtest_stop_ladder.py --window primary`, samples 0–3 | 2010-2019 | §38's populations | LADDER +4.53%, HOLD +6.43% |
| L2 | `backtest_stop_ladder.py --window diagnostic`, samples 0–3 | 2020-2025 | §37's populations | LADDER +7.71% (§37's RANDOM, +7.77%), HOLD +3.67% |
| F | `measure_the_floor.py`, samples 0–3 | 2020-2025 | §37's population | `equal_weight` 7.74%/yr |

R1 to R4 are the swing baseline's evidence on the Strategies screen. L1 and
L2 are §38's diagnostics and the "two numbers" any strategy must beat. F is
checked because it was found to read the ladder: `measure_the_floor.py`
builds its arms on the default exits with only the time stop varied.

## What is reported, whatever it shows

* R1, R2: total return, CAGR, maximum drawdown, Sharpe, trades (counted from
  `backtest_trades`) and refusals.
* R3: resolved windows clearing **0.5** (ADR-0038, unchanged), windows losing
  out of sample, and the mean `edge_retained`, published though not assessed.
* R4: the baseline arm's CAGR and Sharpe.
* L1, L2: per arm, CAGR, maximum drawdown, Sharpe and the exit mix (stop-loss,
  breakeven, trailing, partial profit, delisted), as
  `backtest_stop_ladder_verdict.py` prints them.
* F: each arm's CAGR and maximum drawdown.

**A control that must not move**, or the comparison is not what it says:
the HOLD arm of L1 and L2 closes on the clock only (`price_exits=False`), so
the trail cannot reach it, and it must be identical in both versions.

**How the exit mix is read across the two.** `notrail` has no
`breakeven_stop` label, so its `breakeven_stop` column is zero by
construction and its `trailing_stop` column holds breakeven exits under the
old label, which is what §38 counted as "about 70 trailing exits". Only
`trail`'s `trailing_stop` column counts stops that trailed.

## How it is read

**Nothing is re-graded.** §38's registered verdict, *inconclusive*, stands as
recorded; its criteria are not re-applied to L1. The 0.5 bar, the window
scheme, the costs and every other assumption are as they were.

**What changes in the present tense:** the Strategies screen's findings for
the swing baseline (`strategy/library.py`) take the `trail` figures, with the
superseded ones named in the caveat, because the screen describes the
strategy as it now runs. Documents written as historical records — §37, §38,
`SPLIT_FIX_RERUN_2026-11-29.md`, `THE_FLOOR_2026-11-22.md` — are not
rewritten; each gets a dated note pointing at the results document this
registration produces.

## What is not re-run, and why

Every research trial on the ledger ran on the same engine, so every one ran
without a trailing stop. They are not re-run: the search is closed
(ADR-0040), a trial's result is graded once against criteria registered
before it ran, and re-running 146 trials to see which change would be
re-grading by another name. The results document lists the exposure: any
trial whose exits were the default ladder ran a ladder with no trail.
