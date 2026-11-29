# Re-running what the unfixed crossover rule produced

Committed and pushed **before any of the re-runs below was started**, so what
is compared, and how the difference is read, cannot be chosen after seeing it.
Authorised by the owner on 2026-11-29 ("Yes, re-run them").

**Not a trial.** No hypothesis is registered, the trial ledger does not move,
and nothing here decides whether any strategy is promoted. It corrects
records that were computed with a known defect, and says by how much they
move.

## The defect

Until commit `f67f10c` (2026-11-28), thirteen scripts used a private copy of
`MovingAverageCross` that accepted `splits_on` and never read it, so it read
every split inside its 200-session window as a fall of the split's size. The
canonical rule in `tradeit.backtesting.baselines` has restated its history at
each split since `35b10f7` (2026-09-18). Between `f67f10c~1` and `HEAD`, the
backtest path differs only in that: the copies' removal, and a read-only
`reading()` method nothing in a backtest calls (`git diff f67f10c~1 HEAD --
src/tradeit/backtesting src/tradeit/portfolio src/tradeit/risk`).

## What is re-run

The four results the dashboard and the strategy's evidence rest on, each with
the arguments of its original run (read from the stored runs, not
remembered):

| | script | original output | window | names |
|---|---|---|---|---|
| R1 | `record_decisions.py` | `decision_record.sqlite` | 2015-01-02 → 2016-12-30 | the 15 stored in `backtest_runs.universe` |
| R2 | `record_decisions.py` | `decision_record_2003_2019.sqlite` | 2003-01-02 → 2019-12-31 | the same 15 |
| R3 | `record_robustness.py` | `robustness_record.sqlite` | 2003-01-02 → 2019-12-31, 26 windows + Monte Carlo | the same 15 |
| R4 | `measure_unarmed_rules.py` | printed; 1.70%/yr, Sharpe −0.087 in `RESEARCH_FRONTIER_2026-11-21.md` | 2010-01-04 → 2019-12-31 | its default 27 (`STABLE`) |

## Three numbers for each, so the cause of a difference is known

1. **recorded** — the original, as stored or published.
2. **old rule, today's corpus** — the code at `f67f10c~1`, from a separate
   worktree, against today's `research01.sqlite`.
3. **fixed rule, today's corpus** — the code at `HEAD`.

**(3) − (2) is the effect of the fix**, because the code differs in the rule
alone and the corpus is the same file. **(2) − (1) is the corpus having
changed since the original run**, which is a separate finding and is reported
as one, not folded into the fix.

## What is reported, whatever it shows

* R1, R2: total return, CAGR, maximum drawdown, Sharpe, the number of trades
  (counted from `backtest_trades`, because `backtest_runs.trade_count` was
  never written), and the number of refusals.
* R3: per window, in- and out-of-sample CAGR and `edge_retained`; the count of
  resolved windows clearing **0.5** (ADR-0038, unchanged); the count losing
  money out of sample; and the mean `edge_retained`, which is still published
  though no longer assessed.
* R4: the baseline arm's CAGR and Sharpe.

Nothing is re-graded. The 0.5 bar, the window scheme, the cost model and every
other assumption are as they were; only the rule's split handling differs.

## What happens to the files

**The originals are not touched.** New records are written beside them with a
`_splitfix_2026-11-29` suffix, and the old-rule controls with
`_oldrule_2026-11-29`. Documents written as historical records
(`EDGE_RETAINED_MEAN_2026-11-17.md`, `RESEARCH_FRONTIER_2026-11-21.md`,
ADR-0038) are not rewritten; each gets a dated note pointing at the results
document this registration produces. Where a current-tense statement relies on
a superseded number -- the Strategies screen's 1.70% -- it is corrected.

## What is not re-run, and why

The other nine scripts that used the copy are research trials or exercises
(`backtest_correlation_limit`, `backtest_fit_ranked`, `backtest_sector_limit`,
`exercise_mandate_and_snapshot`, `exercise_opportunity_scoring`,
`paper_session`, `backtest_walkforward`, `backtest_montecarlo`,
`backtest_research01`). The research search is closed (ADR-0040); re-opening
trials is a separate decision. Which of them the ledger cites is listed in the
results document, so the exposure is known rather than assumed.

---

## Correction, 2026-11-29, pushed before the corrected re-runs started

**The universe in the table above is wrong**, and the error is mine, not the
records'. `backtest_runs.universe` is written as `spec.universe[:64]`
(`observability/record.py`), and `A,AAL,AAON,AAPL,AB,ABAX,ABCB,ABM,ABT,ACCS,ACER,ACFN,ACH,ACHV,ACI`
is exactly 64 characters: the first 15 of a longer list, cut off without a
mark. The original runs used the **195-name SIC-coverage universe** (commit
`a804bde`: "504 sessions of 195 SIC-classified names"), which existed only in a
session scratch file since deleted.

It is recovered verbatim from that session's transcript, where it was assigned
as a literal before being written to the file the record commands read; it
holds 195 distinct names, and sorted it begins with exactly the stored 64
characters. It is now saved as `scripts/universes/sic_coverage_195.txt`.

**What was read before this correction**, so nothing is hidden: the first
re-runs used the 15-name prefix and were stopped. R1 on those 15 names gave
18 trades under both rules (the original, on 195 names, recorded 106), and
the October code on today's corpus also gave 18 -- which is how the
truncation was found: the original record traded about 80 distinct
instruments, which 15 tickers cannot produce. Those outputs are set aside
and are not results.

**A second correction to the reading of "(2) − (1)".** Between the original
runs (2026-10-19/20) and `f67f10c~1` the code changed as well as the corpus,
so that difference is "everything since October", not "the corpus". Where it
matters, a run of the October code (`3cc69ee`) on today's corpus separates
the two. Nothing else in the registration changes: the same four results,
the same three-way comparison, the same reported figures.

R4 is unaffected: `measure_unarmed_rules.py` does not use the stored universe;
its 27 names are its own default.
