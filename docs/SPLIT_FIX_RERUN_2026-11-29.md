# The split fix, re-run: what moved, and by how much

**Measured 2026-11-29**, under the registration in
[`prereg/RERUN_SPLIT_FIX_2026-11-29.md`](prereg/RERUN_SPLIT_FIX_2026-11-29.md),
which was pushed before any re-run started and corrected (also before the
corrected runs) when its universe turned out to be a 64-character prefix.
Reproduce with `.venv/bin/python scripts/compare_split_fix.py`.

**Not a trial.** The ledger does not move and nothing is promoted. This
corrects four records computed on a copy of the crossover rule that read every
stock split as a price fall, and says by how much they move.

## The figures

```

R1  decision record, 2015-2016, 195 names
  version     return     CAGR   max DD  Sharpe  trades  scores  orders
  recorded   -0.22%  -0.11%  +9.66%  -0.257     106     204     189
  octcode    -0.22%  -0.11%  +9.66%  -0.257     106     204     189
  oldrule    +0.20%  +0.10%  +9.13%  -0.228     106     204     189
  splitfix   +0.92%  +0.46%  +9.13%  -0.183     108     204     190

R2  decision record, 2003-2019, 195 names
  version     return     CAGR   max DD  Sharpe  trades  scores  orders
  recorded  +51.06%  +2.46% +31.15%  +0.093    1402    1956    2574
  octcode   +51.06%  +2.46% +31.15%  +0.093    1402    1956    2574
  oldrule   +41.08%  +2.05% +31.86%  +0.046    1407    1956    2577
  splitfix  +89.13%  +3.82% +26.08%  +0.249    1376    1923    2515

R3  robustness record, 2003-2019: walk-forward windows (bar 0.5, ADR-0038)
  version   windows resolved clear 0.5 ER < 0 lost OOS  mean ER median ER
  recorded       26       21        13      8       10     4.21      1.68
  octcode        26       21        13      8       10     4.21      1.68
  oldrule        26       21        13      8       10     4.85      1.72
  splitfix       26       22        13      8        9     2.96      1.25

R4  measure_unarmed_rules.py, 27 names, 2010-2019: the baseline arm
  recorded  1.70% a year, Sharpe -0.087 (RESEARCH_FRONTIER_2026-11-21.md)
  oldrule   1.70% a year, Sharpe -0.087, max DD 6.13%, 189 trades
  splitfix  1.91% a year, Sharpe -0.020, max DD 5.64%, 186 trades
```

`recorded` is the original file, untouched. `octcode` is the October code
(`0a130a0`) on today's corpus; `oldrule` is the code at `f67f10c~1`, the
last with the unfixed copy; `splitfix` is `HEAD`. So **`splitfix − oldrule`
is the fix**, `oldrule − octcode` is code that changed between October and
the fix, and `octcode − recorded` is the corpus.

## What it says

**The corpus has not moved.** The October code on today's corpus reproduces
every original figure exactly -- returns, trades, scores, orders, all 26
windows. That also confirms the recovered universe: a wrong list could not
reproduce 1,402 trades to the trade.

**The fix matters most where history is longest.** Over 2003-2019 the rule
that read splits as falls earned **2.05% a year at a Sharpe of 0.05**; the
fixed rule earns **3.82% a year at 0.25**, and its worst fall is **26.1%
rather than 31.9%**. Seventeen years hold far more splits inside a 200-session
window than two do: over 2015-2016 the fix is worth +0.36 points a year, and
on the 27-name 2010-2019 measurement **1.70% becomes 1.91%** (Sharpe −0.087 →
−0.020).

**None of it changes a verdict.** At 1.91% the baseline still earns less than
the 2% cash rate the measurement uses, and 3.82% over 2003-2019 is still far
below the **7.77%** that a random selection through the same stops earned
(`RESEARCH_FRONTIER_2026-11-21.md`; a different window, so a reference, not a
paired comparison). The walk-forward reading is **13 of 22 resolved windows
clearing 0.5 (59%)**, against 13 of 21 (62%) recorded; 8 windows still made
money in sample and lost it out of sample. One window gained an in-sample edge
it did not have before and so became resolvable, and the mean `edge_retained`
falls from 4.21 to 2.96 -- still the near-zero-denominator artefact ADR-0038
describes, which is why the count is what is read.

**Code changed between October and the fix as well**, by less than the fix:
-0.41 points a year over 2003-2019 and +0.21 over 2015-2016. Changes to the
backtest path in that window include charging market impact
([ADR-0028](adr/0028-market-impact-is-charged.md)) and arming the correlation
rule (`f731fdb`), both approved; which of them moved what was not isolated,
because the registration did not ask.

## A defect found on the way

The first re-runs reproduced nothing: the original 2015-2016 record held 106
trades, the re-run 18. **`backtest_runs.universe` keeps only its first 64
characters** -- `spec.universe[:64]` in the recorder, with no mark -- and
`A,AAL,AAON,AAPL,AB,ABAX,ABCB,ABM,ABT,ACCS,ACER,ACFN,ACH,ACHV,ACI` is exactly
64 characters: the start of a 195-name list that existed only in a session
scratch file, since deleted. It was recovered verbatim from that session's
transcript and is saved as `scripts/universes/sic_coverage_195.txt`. The
recorder now stores the whole universe and the column is unbounded (migration
0025). Records written before keep their prefix; the rest was never stored.

## Files

New records sit beside the originals, which are untouched:
`decision_record_splitfix_2026-11-29.sqlite`,
`decision_record_2003_2019_splitfix_2026-11-29.sqlite` and
`robustness_record_splitfix_2026-11-29.sqlite` in `TradeItData/out`, with the
`_oldrule_` and `_octcode_` controls and each run's log. The runbook's
dashboard command now opens the corrected 2003-2019 record.

## What was not re-run

Nine other scripts used the unfixed copy. Five back recorded documents:
`backtest_correlation_limit` and `backtest_sector_limit`
(`PHASE_08_CLOSURE_2026-10-17.md`), `backtest_fit_ranked` (ADR-0039),
`paper_session` (`COST_MODEL_IMPACT_DECISION_2026-10-19.md`, ADR-0028) and
`backtest_research01` (`COST_SENSITIVITY_2026-10-23.md`). Where one of them
compares two arms, both arms ran the same copy, so the defect sits on both
sides of the comparison: their levels are likely understated as R2's was, and
whether their differences moved is not known. No registration in
`docs/prereg/` names any of them. **Corrected the same day:** an earlier
version added "and no section of the signal scoreboard" -- true of the file
names and misleading, because §57 was measured with `backtest_fit_ranked.py`
without naming it. Their re-runs are in
[`SPLIT_FIX_STUDIES_2026-11-29.md`](SPLIT_FIX_STUDIES_2026-11-29.md).

---

> **Note, 2026-12-06.** Every figure above was measured with a stop ladder
> whose trailing rung never engaged: no caller gave it an ATR until
> `c9e7d90`. Re-measured with the trail working in
> [`TRAILING_STOP_RERUN_2026-12-06.md`](TRAILING_STOP_RERUN_2026-12-06.md):
> 3.82% becomes **4.15%** (worst fall 25.1%), 0.46% becomes **3.38%**, 1.91%
> becomes **1.86%**, and the walk-forward reads **13 of 23** with 10 windows
> losing out of sample. This document's figures stand as what was true of the
> split fix.
