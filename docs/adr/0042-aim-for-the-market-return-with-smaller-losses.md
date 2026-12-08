# ADR-0042: Aim for the market's return with smaller losses; beating it waits

**Status:** accepted
**Date:** 2026-12-08
**Approved by:** the owner, in chat, 2026-12-07, accepting the recommendation to
switch the target from *"beat the market"* to *"market returns with smaller
losses"*: *"We can go after beating the market later if new information turns
up, perhaps after we get the application going and start backtesting."*
**Builds on** [ADR-0040](0040-the-signal-search-is-answered.md), which closed
the daily-bar signal search, and on
[`TRAILING_STOP_RERUN_2026-12-06.md`](../TRAILING_STOP_RERUN_2026-12-06.md),
whose figures are quoted below.

## Context

CLAUDE.md puts profitability first. Two different claims hide inside that word,
and the record answers them differently:

* **Beating a simple alternative.** 146 registered trials; none beat the floor
  of owning an equal slice of every name (7.74% a year 2020–2025, 7.57% with the
  trailing stop working). No signal has a validated portfolio edge
  (ADR-0040).
* **Taking the market's return with smaller losses.** This one is measured, in
  both decades the corpus can test, with the stop ladder against holding the
  same names (mean of four samples, base costs):

  | | ladder CAGR | ladder worst fall | holding CAGR | holding worst fall |
  |---|---|---|---|---|
  | 2010–2019 | 3.86% | 12.42% | 6.36% | 23.68% |
  | 2020–2025 | 8.16% | 13.76% | 3.63% | 34.82% |

  **The smaller fall holds in both decades. The return does not**: 2010–2019
  gave up 2.5 points a year for it, and 2020–2025 gained 4.5. Any statement of
  this result carries both rows; quoting 2020–2025 alone is the one-window
  claim §38 and ADR-0038 exist to stop.

Until 2026-12-07 the product was framed against the first claim only, so a
system that does the second had nothing it could honestly say it was for.

## Decision

1. **The target for now is the market's return with smaller losses**, judged
   per horizon. A strategy or portfolio is presented by its return *and* its
   worst fall against the plain holding of the same names over the same window
   — never by return alone, and never as beating the market.
2. **Platform work is prioritised by that target**: risk controls that run
   (the trailing stop now does; the rules the plan still reports as `NOT
   ARMED` -- pyramid, drawdown halt, daily loss -- are candidates, each by its
   own scoped proposition with a measured before and after), a book that
   survives restarts, and surfaces that show what each horizon holds, would do
   and refused. Retirement is the horizon this target fits best, because a
   smaller fall is worth most to the longest holder; Day stays declined without
   intraday data.
3. **Beating the market is deferred, not abandoned.** It reopens on new
   information, as ADR-0040 already defines it — and the owner names one more
   source: what the running application and its backtests turn up. That is new
   information only when it is a result the record did not hold before, not a
   parameter not yet tried.
4. **Nothing is re-graded.** The ledger stays at 146, the hurdle where it
   stands, the floor as measured.

## What this does not decide

* **No promotion threshold.** "Smaller losses" is a direction, not a number.
  Any threshold a strategy must meet to climb the readiness ladder under this
  target is a backtesting assumption, so it comes as its own scoped
  proposition and is **registered before the run it judges** — never chosen
  after reading one.
* **No live trading.** The ADR-0004 interlock stands; a smaller worst fall on a
  backtest is not authority to put money behind it.
* **No purchase.** It does not reopen the intraday purchase declined on
  2026-11-23.

## Alternatives rejected

* **Keep "beat the market" as the only target.** Rejected: after 146 honest
  trials it leaves the product with nothing it may claim, and it pressures
  every next result toward the over-fitted backtest this system is built to
  refuse.
* **Present 2020–2025 as the result.** Rejected: it is the decade the ladder
  won outright, and 2010–2019 is the decade it cost return. Showing one is the
  survivorship of windows.
* **Lower the floor to something the strategies beat.** Rejected outright, for
  ADR-0040's reason: moving a bar after seeing the data is laundering.
