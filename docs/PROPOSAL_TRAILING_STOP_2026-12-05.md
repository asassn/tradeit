# Proposal: make the trailing stop do what the strategy says it does — 2026-12-05

**Status:** approved by the owner on 2026-12-05 ("Yes, approve it") and built
at `c9e7d90`; the re-measurement is in
[`TRAILING_STOP_RERUN_2026-12-06.md`](TRAILING_STOP_RERUN_2026-12-06.md). The
text below is the proposal as approved. When it was written, nothing described
here had been changed. It changes trading logic (how the stop moves) for every backtest
and for the swing paper book, which is why it is a scoped proposition rather
than a fix made on sight (`CLAUDE.md`, *Constraints on the work itself*).

## The decision, in one sentence

**Wire the missing volatility measure into the stop, so that a position up 12%
or more has its stop follow the price up instead of sitting at the entry price,
everywhere at once — backtests, the paper book and the plan — and then
re-measure the figures that ran without it.**

## What is wrong

Every strategy here declares a stop that climbs three rungs: the **initial**
stop (8% below entry for the swing baseline), **breakeven** once the trade is up
one unit of risk (+8%), and a **trailing** stop once it is up one and a half
(+12%), which follows the highest price since entry at three times the stock's
average daily range (ATR) below it, and never moves down.

**The third rung has never run.** The ladder only trails when it is handed an
ATR, and no caller has ever handed it one. Measured by reading every place a
stop context is built:

| where the stop is decided | ATR given | since |
|---|---|---|
| backtest engine — `backtesting/engine.py`, `_context` | `atr=None` | the engine's first commit, `df65cbd` |
| swing paper book — `execution/live_shape.py`, `_decide` | not passed (defaults to `None`) | its first commit |
| the plan from a recorded or declared book — `decide/runner.py` (twice) | `atr=None`, commented as deliberate | its first commit |

The plan already says so on screen: `decide/plan.py` lists `trailing_stop` as an
absent control — *"the stop can reach breakeven but never trail"*.

**What that costs.** A holding that runs up 40% keeps its stop at the entry
price. It can give back the whole gain before it is sold, and it is then
recorded as a trade that broke even. The risk control the strategy screen
describes protects the loss, and never the profit.

## A second defect, found while reading: breakeven exits are recorded as trailing exits

`StopLadder.evaluate_exit` labels any stop hit as `trailing_stop` when the stop
sits above where it started. A breakeven stop sits above where it started. So
**every exit this platform has ever recorded as a "trailing stop" was a
breakeven exit**, because no trail ever existed to produce one.

The one document that reads those labels as evidence is
`SIGNAL_SCOREBOARD.md` §38: *"trailing exits went from 0 to about 70 per sample"*
after the engine began applying stop moves at `485a613`. The engine fix was
real, because breakeven moves started taking effect. The word "trailing" was
not. §38 is a historical record and would get a dated note rather than an edit.

This label changes no trade, and fixing it is a bug fix inside my own remit. It
belongs with this change because the new exits would otherwise share a label
with the old ones, and the record could not tell them apart.

## What would change

1. **One ATR function, called from all three places.** It would be Wilder's
   14-session ATR (`atr_period` is already declared as 14), from daily bars up to
   and including the decision close, so nothing is read from the future. It
   would be computed on the **same share basis as the stop**: when a holding has
   split during the window, the earlier bars are restated by the split ratio
   first, exactly as the moving-average rule's history has been since
   `35b10f7`. Otherwise a 2-for-1 split would read as a day with a 50% range, and
   the trail would jump. It would live in one place, so the backtester and the
   paper book cannot drift apart.
2. **"Highest since entry" would mean the same thing in both.** Today the
   backtester tracks the bar's **high** and the paper book tracks the
   **close**. That made no difference while nothing trailed, but once something
   does, it would. The ladder's own definition is the high (`portfolio/stops.py`:
   *"A trail computed from closes ignores the intraday extreme it is supposed to
   follow"*), so the paper book would move to the high. A short follows the low,
   mirrored, as it already does.
3. **Breakeven exits would get their own label**, and a trailing exit would mean
   a stop that actually trailed. Exit reasons are stored as text, so this needs
   no migration.
4. **The plan stops listing `trailing_stop` as an absent control.** The check
   that produces that line measures the wiring rather than asserting it, so it
   would go quiet without being edited.

**What does not change:** the settings themselves. They stay at 8% initial,
breakeven at 1R, trail from 1.5R at 3 ATR, a 40-session time stop, and a third
taken off at 2R. Those are the platform's declared defaults. §38 tested the
ladder against simply holding and found the result **inconclusive**, so *"the
default exits stand"*. This proposal makes them run. It does not re-choose them.

## Decided before measuring, and not reversed by the measurement

The numbers that come back after this change are re-measurements of a corrected
engine, in the same way §39 re-ran §7, §28 and §36 after `485a613` and
**added no trials**. **The fix stays whatever they show.** Turning the trail
back off, or tuning 1.5R or 3 ATR because a re-run looked better or worse, would
be choosing exit parameters by looking at results. That would be a registered
trial under ADR-0040, with its own case for new information. The ledger stays at
146 and the hurdle at 2.6610.

## How it would be tested

- **Synthetic, before any real data:**
  - a price path that rises to +12% and keeps rising moves the stop up, at
    exactly highest − 3 × ATR, and never down;
  - a path that rises to +12% and falls back exits at the trail, labelled
    trailing;
  - a path that reaches +8% and falls back exits at entry, labelled breakeven;
  - a split inside the ATR window leaves the trail where the unsplit path puts
    it;
  - the ATR on a session uses no bar after that session.
- **The same path through the backtester and through the paper book must
  produce the same stops and the same exits, session by session.** This is the
  test that stops the two from drifting apart again. Today nothing would catch
  it, because nothing trails.
- **A guard against regression:** the absent-control check must report the
  trail present on any plan that holds a position. If a future caller forgets to
  pass the ATR, that check fails a test instead of quietly saying "absent" on a
  screen.
- The full validation baseline (pytest with the test database, ruff check, ruff
  format, mypy, web).

## What would be re-measured afterwards

Every figure below ran through the ladder without a trail. Each would be re-run
on the same script, universe, period, samples and costs as recorded, with the
new figure added beside the old one under a dated note (never in place of it):

- the swing baseline's evidence on the Strategies screen
  (`SPLIT_FIX_RERUN_2026-11-29.md`):
  - 1.91% a year on 27 stocks, 2010–2019;
  - 3.82% a year on 195 stocks, 2003–2019, with a worst fall of 26%;
  - 13 of 22 walk-forward windows;
  - a random selection through the same stops earning 7.77% a year, 2020–2025;
- §38's diagnostics, ladder against holding. The registered verdict,
  *inconclusive*, stands as recorded and is not re-graded (ADR-0040, decision 3).
  The diagnostics (CAGR, worst fall and exit mix in both decades) are re-run so
  the record says what a real trail does;
- the "two numbers" benchmark §38 set for any strategy: a random selection
  through the ladder, +4.53% for 2010–2019 and +7.71% for 2020–2025.

The 7.74% floor (`THE_FLOOR_2026-11-22.md`) runs through its own fixed
8% stop and the time stop, not through the ladder. It would be checked, not
assumed, and re-run only if it turns out to read the ladder.

## What it does to the paper book today

**Nothing, yet.** Measured from `paper_swing.sqlite` at the 4 December close:
the three open holdings have reached at best **0.13R, 0.43R and 0.27R** (CSL is
the first). The trail starts at 1.5R. The change applies from the next nightly
session, and each holding's highest price since entry is already stored, so no
history needs rebuilding.

## Cost of being wrong

- **If this is approved and the trail turns out to cost return:** it costs
  paper results, not money, because live trading is locked. The re-measurement
  says by how much, and changing it then is a registered trial.
- **If it is not done:** the Strategies screen goes on describing a risk control
  that does not run, the record goes on calling breakeven exits trailing exits,
  and every evidence figure goes on claiming a ladder it never ran.

## Alternatives rejected

- **Declare the trail off, so the description matches what ran.** Nothing would
  need re-measuring, and it is the cheaper option. Rejected because it removes,
  by default, the only part of the ladder that protects a gain. §38 found the
  ladder's value lay in protection: on 2020–2025 it held the worst fall to 17%
  against 35% for holding. The rung that protects a winner is the one that never
  ran. Removing a declared risk control because it was never wired would be
  deciding a strategy parameter by accident.
- **Wire it into the paper book only.** Rejected. The paper book would then run
  machinery no backtest has measured, which is the gap this proposal closes.
- **Compute ATR from the close-to-close change instead of the true range.**
  Rejected. The setting is named and documented as ATR, and the kernel
  (`analytics/kernels.py`, `atr`) already exists and is tested.
