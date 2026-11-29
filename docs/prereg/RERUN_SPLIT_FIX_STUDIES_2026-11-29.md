# Re-running the older studies that used the unfixed crossover

Committed and pushed **before any of these re-runs started**. Authorised by
the owner on 2026-11-29 ("Yes, re-run them"), following
[`RERUN_SPLIT_FIX_2026-11-29.md`](RERUN_SPLIT_FIX_2026-11-29.md) and its
results in [`../SPLIT_FIX_RERUN_2026-11-29.md`](../SPLIT_FIX_RERUN_2026-11-29.md).

**Not a trial.** No ledger spend, nothing promoted. Each study below measured
an A/B in which both arms used the copy of `MovingAverageCross` that read stock
splits as price falls. The question is whether the fix changes what each
study concluded.

## The studies, and what each published

| | script | where it is cited | arguments | published |
|---|---|---|---|---|
| S1 | `backtest_sector_limit.py` | `PHASE_08_CLOSURE_2026-10-17.md` | defaults (15 large caps, 2010-2019) | the cap binds by resizing; return 5.19% → 5.09% |
| S2 | `backtest_correlation_limit.py` | `PHASE_08_CLOSURE_2026-10-17.md` | defaults | at 0.75, 0 of 66 pairs breach and nothing changes |
| S3 | `backtest_fit_ranked.py` | ADR-0039; `SIGNAL_SCOREBOARD.md` §57 | `scripts/universes/sic_coverage_195.txt`, 2010-2019, score range [0, 0.20] | DiversityAware 802 trades, 48.31%, Sharpe 0.28; OpportunityFit 800, 44.40%, 0.25 |
| S4 | `backtest_research01.py` | `COST_SENSITIVITY_2026-10-23.md` | defaults, `--cost-multiplier` 1 and 2 | CAGR 0.61% → 0.52% (−0.09 pp), 96 trades |

**Not re-run: the market-impact decision** (`COST_MODEL_IMPACT_DECISION_2026-10-19.md`,
ADR-0028). It used `paper_session.py` only to pass dollar volume to the cost
model; the figures it rests on are the cost model's own arithmetic (6.5 bps per
side, 26.5 at the 2% participation cap), which no crossover reading enters.
Recorded so its absence is a finding, not an omission.

## How each is compared

Two arms on today's corpus: the code at `f67f10c~1` (the unfixed copy) and
`HEAD` (the fix). Between them only the rule differs, so **their difference is
the fix**. Each is also set beside its published figure; the gap between the
published figure and the unfixed arm is code and data that changed since
publication (the corpus has not moved since October, per the results above),
and it is reported, not attributed.

## What decides whether a conclusion "changed"

Fixed here, before any number is read:

* **S1**: the conclusion changes if, under the fix, the cap no longer moves
  the return at all (it would then neither resize nor refuse).
* **S2**: the conclusion changes if, under the fix, the default limit alters
  the trade list -- it was published as binding on nothing.
* **S3**: the conclusion changes if the fit ranker no longer does worse than
  `DiversityAwareRanker` on return **and** Sharpe in sample; it was published
  as losing on both.
* **S4**: the conclusion changes if doubling every cost moves CAGR by more
  than 0.5 pp, or the baseline's CAGR at the declared costs rises above the
  2% cash rate the harness uses (it was published as `below_hurdle` with
  nothing to stress).

Anything else that moves is reported as a level, not a changed conclusion.
Every figure each script prints for these comparisons is kept in its log.
