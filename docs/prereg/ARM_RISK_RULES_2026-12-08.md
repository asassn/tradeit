# Arming the three risk rules that have never run

Committed and pushed **before any armed run below was started**, so what is
compared and how it is read cannot be chosen after seeing it. Asked for by the
owner on 2026-12-08 (*"proceed with recommended next step 3"*: measure, before
and after, the three safety rules that have never run, so the decision to
switch them on is taken on numbers). The decision itself stays the owner's:
installing a rule changes what a backtest measures (CLAUDE.md).

**Not a trial.** No return hypothesis is registered, the ledger stays at 146,
the hurdle where it stands, and nothing is promoted. The question is what each
rule does to the worst fall and to the return — ADR-0042's two numbers.

## The rules, at the thresholds already declared

| arm | rule | threshold (`StrategyConfig`, unchanged) |
|---|---|---|
| `pyramid` | `PyramidRule` | adds only to a winner up ≥ 3%, stop raised, ≤ 2 entries; refuses every add where `allow_pyramiding` is off |
| `drawdown_halt` | `DrawdownHaltRule` | no new position at ≥ 15% below the running peak |
| `daily_loss` | `DailyLossRule` | no new position after a session that lost ≥ 3% |
| `all_three` | all of the above | |

**No threshold is varied, and none will be after this is read.** A different
value is a separate proposition with its own registration.

## The fix that makes two of them measurable

Until this commit `DrawdownHaltRule` and `DailyLossRule` took their reference
value only from the constructor, and a rule set is built once per run, so they
measured from inception (`scripts/measure_unarmed_rules.py`). They now read
`PortfolioState.peak_equity` and `.session_open_equity`, which the backtest
engine fills each session from its own marks, and **refuse when neither is
known** rather than wave a trade through. No rule in `base_rules` reads either
field, so no archived result moves — confirmed below by the controls.

## What is run — `scripts/measure_armed_rules.py`

| set | what | control it must reproduce first |
|---|---|---|
| **S** | the swing baseline (`record_decisions.py`'s engine), 195 names, 2003-2019 | 4.15%/yr, worst fall 25.06%, 1,432 trades (`TRAILING_STOP_RERUN_2026-12-06.md` R2) |
| **L1** | §38's ladder arm, samples 0-3, base costs, recovery 1.0, 2010-2019 | the `trail` rows of L1 |
| **L2** | the same, 2020-2025 | the `trail` rows of L2 |

Each set runs `control` and the four armed arms. L1 and L2 also run the
unarmed HOLD arm per sample: the plain holding ADR-0042 sets every result
beside. **Checked before registering, with no rule armed:** S's control gave
4.15%, 25.06%, Sharpe 0.285, 1,432 trades, and L2 sample 0 gave the published
ladder (9.53%, 12.79%, 364 trades) and hold (8.13%, 30.42%, 276) rows exactly.

Recorded per run: CAGR, worst fall, Sharpe, trades, and per armed rule how
many proposals it was consulted on, how many it refused, on how many sessions,
and whether a halt ended the run engaged (below).

## How it is read — decided now

For each rule, in each of **S**, **L1** (mean of 4 samples) and **L2** (mean
of 4): ΔDD = armed worst fall − control worst fall, ΔCAGR = armed CAGR −
control CAGR, both in percentage points.

1. **Never bound** — no refusal in any of the nine runs: reported as such.
   Recommendation: arm it, because it costs nothing measured and guards a case
   the record has not shown. Stated plainly as untested rather than as proven.
2. **Recommend arming** when ΔDD ≤ 0 in all three sets, ΔDD < 0 in at least
   one, and in every set the return given up is no larger than the fall saved
   (ΔCAGR ≥ ΔDD).
3. **Recommend against** when ΔDD > 0 in any set — a safety rule that deepens
   the worst fall anywhere is not one — or on a lock-up.
4. **Otherwise the trade is stated and the default is against**: a smaller
   fall bought with more return than it saves loses the "market's return" half
   of ADR-0042's target.

**Lock-up.** A drawdown halt with no reset can strand the book in cash: with
no new positions the account cannot recover to within 15% of its peak, so the
halt never lifts. A halt still refusing in the last month of a run, after an
unbroken engagement of at least 252 proposal-sessions (gaps under 22 sessions
joined), is reported as a **lock-up**, and the rule is recommended against in
its current form whatever its ΔDD — a redesign would be its own proposition.

**`all_three`** is reported as a check on interaction: if its worst fall is
higher than the best single arm's in any set, that is reported. The
recommendation is per rule; arming several means arming the ones rule 1 or 2
recommends.

## What follows from the owner's decision, not from this

If the owner approves arming a rule: it joins `BEYOND_THE_ARCHIVE` in
`decide/runner.py` (the paper book and the plan), the paper path is wired to
supply the running peak and session-open equity, and the Strategies screen
says the rule is armed. `base_rules` stays frozen, so the archive remains
reproducible. Nothing here re-grades a trial or authorises live trading.
