# The Retirement paper books

Committed and pushed **before either book decided anything**: both decide from
2026-12-14, the first session no record held when this was written (the
forward record's last was 2026-12-11). Asked for by the owner on 2026-12-12
(*"proceed to next recommended step retirement paper portfolio"*).

**Not a trial.** No return hypothesis is registered, the ledger stays at 146,
nothing is promoted, and no threshold is set. These books are run forward to
see whether ADR-0042's one measured success holds on data nobody had seen.
**Paper money only.** The ADR-0004 interlock stands.

## What runs

Two books of $100,000 each, beside the swing book, advanced every night by
`ops/forward_daily.py` after the price capture:

| book | file | what it is |
|---|---|---|
| **retirement-ladder** | `paper_retirement_ladder.sqlite` | §38's stop-ladder arm: the configuration ADR-0042 records as meeting the target |
| **retirement-hold** | `paper_retirement_hold.sqlite` | the same picks, held to the 63-session clock with no price exits: the yardstick ADR-0042 reads every result against |

The rules, one definition in `src/tradeit/strategy/retirement.py`, each value
pinned by `tests/unit/test_retirement_books.py` to the script that measured it:

* **Universe:** the 195 names the nightly capture records (the swing book's).
* **Picks:** on 2026-12-14 and every 63rd exchange session after it, a random
  fifth of the eligible names. Eligible: at least 100 sessions of history, a
  close at or above the platform's minimum price, 20-session average dollar
  volume of at least $1,000,000, a usable ATR, and a finite 60-session
  volatility. "Random" is a hash of seed 20260918, security and date, so both
  books draw **the same names**, and a re-run draws them again.
* **Exits:** the ladder book uses the platform's stop ladder at its declared
  defaults — an 8% initial stop, moved to breakeven at 1R, trailing at 3 ATR
  from 1.5R, a third sold at 2R — and a 63-session time stop; the hold book
  only the time stop. No adding to a holding.
* **Sizing and risk:** `RiskBasedSizer` with costs, `base_rules`, and the two
  rules the owner armed on 2026-12-08 (pyramid, daily loss) — §38's build plus
  those two, which never bound in its sets.
* **Why random:** no signal has passed (ADR-0040). A random fifth claims no
  skill; what the ladder adds to it is risk control.

## What the same build did on these 195 names before

Run once, through the backtest engine, on 2022-01-03 to 2026-09-04 — the most
recent stretch the corpus holds. **In sample and context only, not evidence**:

| | a year | worst fall |
|---|---|---|
| stop ladder | 3.77% | 11.42% |
| plain holding | 5.48% | 27.15% |

On these names the ladder gave up return for a much smaller fall — the
2010-2019 pattern, not 2020-2025's. Nothing below depends on it.

## Two places the paper book and the backtest differed — found building this

Both books were also run through the paper loop over the same stretch, and the
two paths were compared trade by trade.

1. **A partial sale was rounded differently** — a third of 220 shares sold 73
   in the backtest and 72 on paper. **Fixed in this commit**: both now call one
   rule, `portfolio.stops.exit_quantity`, the backtester's, because the
   published results were measured with it.
2. **A stock already held is never re-bought or added to on paper.** The
   backtest sells a holding whose 63 sessions are up and buys it straight back
   if the same rebalance picks it again; the paper loop drops held names before
   deciding, and gives the slot to the next pick. Over 2022-2026 this left 224
   of 228 entries identical and moved the final value: ladder $118,123 on paper
   against $118,846; hold $124,212 against $128,259. **Not fixed here.** It
   cannot matter before the second rebalance, about 63 sessions after
   2026-12-14, and it reaches beyond these books — it means the swing book's
   armed `PyramidRule` never sees an add to judge. It is the next piece of work,
   to be finished before that rebalance, and recorded in its own commit.

## How it is read

Reported at every rebalance, and on request: each book's return since
2026-12-14 and its worst fall from a peak, side by side, and both beside the
swing book. ADR-0042's reading: does the ladder hold the worst fall well below
holding's, and at what cost in return?

**No pass mark is set.** A year is four rebalances and a few hundred trades —
too little to call a result either way, and a threshold chosen now would be a
number without evidence behind it. A first written reading is due after the
fourth rebalance (about December 2027). Any threshold for promoting either
book would be a separate proposition, registered before that reading.

## What this does not do

It does not put the books on screen: the dashboard shows the swing book only,
and showing Retirement beside it, never merged, is separate work. It does not
re-grade a trial, change the swing book, or authorise live trading.

## Addendum, 2026-12-13 — the second difference fixed, before either book decided

Added after registration and before 2026-12-14, the books' first decision
session; nothing above is changed. Finished as the registration said it would
be, in its own commit:

* **Held names now reach the rules**, as in the backtester: the paper loop no
  longer drops a candidate it holds. A name sold on a rebalance and picked
  again is bought back as a **new** holding, with its own stop, date and
  ladder, and recorded as a new `positions` row rather than an update of the
  old one. An add to a holding keeps the holding's stop, as the backtester's
  does.
* Re-run both ways over 2022-01-03 to 2026-09-04: **228 of 228 entries
  identical, every size identical, final values equal to the cent** — ladder
  $118,846.33, hold $128,258.87 on both paths.
* **It reached the swing book too.** Its armed `PyramidRule` now sees adds:
  over 2003-2019 on paper it refused 25, the count the 2026-12-08 measurement
  recorded. That run also found a split leaving 0.125 of a share held for
  thirteen years in one of twelve position slots; the paper venue now accepts
  an order that closes a whole fractional holding, as a broker pays out a
  fraction. The one remaining swing difference is the documented one: an
  entry that fills through its own stop is refused by the backtester and kept
  on paper, because live shares cannot be un-bought.

## Addendum, 2026-12-19 — the first week, and the sector limit left off

Nothing above is changed. Read from the two books' own records after the
2026-12-18 session; five sessions, so **a description, not a result**.

* **First decision, 2026-12-14:** 36 names drawn, 12 entered at the 2026-12-15
  open, 24 declined, every one on `max_positions` (12). Both books hold the
  same 12 in the same sizes and are equal to the cent — $100,846.59 at the
  2026-12-18 close — as they must be until the ladder sells something. The
  ladder has moved two stops to breakeven (KLAC, NBR) and sold nothing.
* **Two flags show on the dashboard, and neither is a rule firing.** They are
  the risk snapshot's reading of the book as it stands
  (`risk/snapshot.py`), which no rule acts on for a holding already bought:
  * `sector_exposure` from 2026-12-15: 7 of the 12 fall in the SIC division
    "Manufacturing", 43% of equity against the 30% line.
  * `portfolio_heat` on 2026-12-18: 6.13% against 6%. Heat is price less stop,
    so it rose as the winners did; the heat rule binds a new buy, not a
    holding.
* **The sector limit stays off for these two books — the owner's decision,
  2026-12-19.** They run §38's build: `base_rules`, which is frozen and holds
  no `SectorExposureRule`, plus the two armed rules.
  **Rejected:** installing `SectorExposureRule` as the swing book does. It
  would make the paper book a different build from the one measured, five
  sessions into a reading that needs four rebalances; and the division it
  would act on pools drug makers, metal cans, grain milling, wiring
  equipment, furniture, vehicles and optical instruments (the seven holdings'
  SIC codes: 2834, 3411, 2040, 3640, 2510, 3711, 3827), so a 30% cap on it
  measures the label more than the concentration. To be looked at again at
  the first reading, as its own scoped proposition if at all.
