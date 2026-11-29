# The older crossover studies, re-run with the split fix

**Measured 2026-11-29**, under
[`prereg/RERUN_SPLIT_FIX_STUDIES_2026-11-29.md`](prereg/RERUN_SPLIT_FIX_STUDIES_2026-11-29.md),
pushed before any of these runs started; that registration also fixed, in
advance, what counts as a changed conclusion. Two arms on today's corpus: the
code at `f67f10c~1` (the copy of `MovingAverageCross` that read stock splits as
price falls) and `HEAD`. Their difference is the fix. Logs are
`TradeItData/out/study_{oldrule,splitfix}_2026-11-29_S*.log`; every figure
below is copied from them.

**Not a trial.** Ledger unchanged at 145. Nothing is promoted or switched.

## The figures

| | published | unfixed rule, today | fixed rule, today | conclusion |
|---|---|---|---|---|
| **S1** sector cap, 15 large caps, 2010-2019 (total return, off → on) | 5.19% → 5.09% | 6.24% → 6.16%, 96 trades both | 7.74% → 7.64%, 95 trades both | **unchanged**: the cap binds by resizing, refusing nothing |
| **S2** correlation limit 0.75, same universe | 0 of 66 pairs over the limit; nothing changes | 1 of 66; 96 → 92 trades, 6.24% → 5.99% | 1 of 66; 95 → 91 trades, 7.74% → 7.48% | **changed, but not by the fix** -- see below |
| **S3** fit ranker vs DiversityAware, 195 names, 2010-2019 | 802 → 800 trades; 48.31% → 44.40%; Sharpe 0.28 → 0.25 | 804 → 800; 47.37% → 42.90%; 0.27 → 0.23 | 792 → 776; **54.66% → 55.54%; 0.33 → 0.34** | **changed by the fix**: the fit ranker no longer loses in sample |
| **S4** costs ×1 → ×2, 15 large caps, 2010-2019 (CAGR) | 0.61% → 0.52% (−0.09 pp), 96 trades, Sharpe −0.84 | 0.61% → 0.52%, 96 trades, −0.84 | 0.75% → 0.67% (−0.08 pp), 95 trades, −0.76 | **unchanged**: below hurdle, nothing to stress |

## What changed, and what it means

**S3 is the one conclusion the fix overturns.** §57 published "in sample it
loses" -- the fit-aware ranker earned 44.40% against 48.31%, Sharpe 0.25
against 0.28. On the fixed rule it earns **55.54% against 54.66%, Sharpe 0.34
against 0.33**. By the registered test (worse on both return and Sharpe) the
published conclusion no longer holds. What replaces it is not "the fit ranker
wins": a 0.9-point difference over ten years on one universe, in sample and
unregistered, is no measurable difference at all. The honest restatement is
**in sample the two rankers are indistinguishable**, where §57 said the fit
ranker cost about four points. §57 also said, and this stands: "what it is
evidence of about profitability: nothing whatsoever." **Nothing switches.**
Which ranker a book uses is trading logic, and the paper book's is unchanged.

**S2 changed between publication and today, by the same amount under both
rules, so not because of the fix.** Published: no pair over 0.75, the limit
inert. Today: one pair at 0.77, and the limit refuses 4 trades. Correlations do
not read the crossover, so the rule could not have caused it; and **the Phase 8
code itself (`2717846`) run on today's corpus gives the same 1 of 66 and the
same 4 refusals**, so neither did the 2026-11-21 consolidation of the
correlation calculation. What remains is the corpus changing between 17 and 20
October (it has not moved since; see `SPLIT_FIX_RERUN_2026-11-29.md`), or the
published run's arguments differing from the defaults. Which one was not
established. Either way **Phase 8's "the limit does not bind on fifteen large
caps" is no longer true of today's data**; its methodological point -- "it ran
and nothing happened is not an exercise" -- is unaffected.

**S1 and S4 keep their conclusions**, at slightly higher levels. S1's published
5.19% → 5.09% came from the script's first version during development
(`PHASE_08_CLOSURE_2026-10-17.md` says so); today's Phase 8 code gives 6.24% →
6.16%, matching the unfixed arm.

## The fifth study: nothing to re-run

The market-impact decision (`COST_MODEL_IMPACT_DECISION_2026-10-19.md`,
ADR-0028) used `paper_session.py` only to pass dollar volume to the cost model.
The figures it rests on -- 6.5 bps per side, 26.5 bps at the 2% participation
cap -- are the cost model's arithmetic, and no crossover reading enters them.

## Found on the way, not re-run

Two more results rest on the unfixed copy and were not in the five:

* the **daily risk record** in `PHASE_08_CLOSURE_2026-10-17.md` (2,516
  sessions, "held nothing" on 35.5%, breach counts), produced by
  `exercise_mandate_and_snapshot.py`, which imported the copy; and
* the **final equity** of `PHASE_11_AUDIT_2026-10-18.md` (143,331.79), already
  marked as not standing by `PAPER_SESSION_RESUME_2026-11-24.md` for another
  reason.

Both are descriptive records of the machinery rather than comparisons any
decision rests on.
