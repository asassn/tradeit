# The swing paper book runs forward, one session a night

**2026-11-28.** Not a trial; the ledger does not move (145). Approved by the
owner the same day ("proceed to recommended next step": a daily paper run).

## What runs, and when

Every night, inside the existing 22:10 capture job (`ops/forward_daily.py`),
after the captures and the reports:

```
paper_live_shape.py --tickers <both vendor universes> --start 2025-06-02 \
    --forward out/paper_backfill.sqlite --forward out/forward.sqlite \
    --decide-from 2026-11-27 --end latest \
    --record out/paper_swing.sqlite --name swing-paper --resume
```

* **Book:** `out/paper_swing.sqlite`, portfolio `swing-paper`, mode `paper`,
  $100,000, inception 2026-11-27. Nothing was recorded at setup.
* **First decision: 2026-11-27**, the first session no record held when the
  book was set up (the forward record then ended 2026-11-25). A paper book that
  decided on sessions already seen would be a backtest with a paper label.
* **Strategy:** the moving-average baseline, unchanged — 50/200, 8% stop, the
  platform's stop ladder and five risk rules. No parameter was touched. It is
  the decision machinery running on real forward data, **not a strategy with a
  validated edge**; none exists (ADR-0040, `SIGNAL_SCOREBOARD.md`).
* **Universe:** the 195 captured names, resolved per date; 189 admitted.

**In the capture job, not a second scheduled job.** A separate agent at a later
hour would be ordered after the capture only by the clock, and a long capture
or a laptop that slept through one and woke for the other would decide on a
session the record did not yet hold. A paper problem never changes the job's
exit code or costs a capture.

**See it on the dashboard** — the home screen since 2026-11-28:

```
tradeit dashboard --record out/decision_record.sqlite --corpus research01.sqlite \
    --forward out/forward.sqlite --paper out/paper_swing.sqlite
```

It shows equity since inception, cash, drawdown, heat, the holdings marked at
the last captured close, orders waiting to fill, recent orders and closed
positions. The book is opened read-only at the driver. A book with no close
recorded says so rather than showing zeros, a holding with no captured price
shows a dash rather than its cost, and an ambiguous ticker shows its id.

**What it refused is recorded and shown** (added the same day). Each session
journals one `decision` row — candidates considered, entered, exits, declined
— and one `declined` row per candidate turned down, naming the stage and every
reason: the **ranker**, a **risk** rule, the **sizer**, or **rounding** to zero
shares. The `decision` row is written even when nothing was declined, so the
page can say "nothing refused" only when that was recorded; a book written
before then says the refusals were *not recorded*. Through `record_entry`, the
journal's one writer, into `journal_entries` — no new table.

Measured on a 195-name book over 2012-2014: **82 refusals**, 42 by risk rules
(24 position limit, 11 sector limit, 7 both) and 40 by the sizer (39 out of heat
budget, 1 liquidity). The engine reports a sizer refusal as a REJECT named
`sizer`; it is recorded as **sizing**, because a full book and a size too small
to place have different remedies. Recording changed no decision: final equity
124,305.08 with and without it. On the forward book's first eight scratch
sessions nothing was refused — every candidate was bought.

Or inspect it with `tradeit plan --book out/paper_swing.sqlite --portfolio
swing-paper --forward out/paper_backfill.sqlite --forward out/forward.sqlite
--tickers ... --start 2025-06-02 --as-of <next session>`.

## The data, which is what most of this took

`research-01` ends **2026-09-04**. The nightly capture began **2026-10-14** and
writes to a different file and table. A 200-session average needs the five
weeks between.

**The backfill.** The same capture, same vendor per security, one request per
symbol — 92 to Tiingo, 298 to EODHD, the size of a normal night — fetched
2026-08-17 to 2026-10-20 into `out/paper_backfill.sqlite`. **Not into the
forward record**, whose claim is that every bar in it was captured on the day.
195 of 195 symbols, none silent. **The backfill file must be kept**: the book's
signal is re-derived from it every night.

**Both seams measured before anything was built on them:**

| seam | paired closes | median difference | over 0.5% |
|---|---|---|---|
| backfill vs `research-01`, 08-17 to 09-04 | 2,925 | **0** | 1 (ROYL, a sub-cent quote rounded differently) |
| backfill vs forward record, 10-14 to 10-20 | 826 | **0** | 1 (ACH, a delisting) |

Same vendor on 826 of 826 shared sessions.

**`tradeit.forward.paper_data.SplicedSessionData`** joins the three and refuses,
by name and reason, any security whose join it cannot show is one series. On
the real data, 6 of 195:

| | refused because |
|---|---|
| ACH | the two records disagree on 2026-10-20 |
| ROYL | the record and the corpus disagree on 2026-08-18 |
| ELME, MGPI, NWE | no bar on 14, 11 and 3 sessions after the corpus ends |
| MPU | a 17.2x move on 2026-09-16 that no recorded action explains |

A session missing for *every* security raises instead of refusing one name — a
hole in the record, not a quiet security. Twelve tests; eleven mutants, all
caught. A held security the splice refuses **stops the paper run**: its bars are
withheld, so it would be carried at its last price for ever and its stop would
never fire.

**Not caught: a split under 2x.** The forward record holds no corporate actions,
so a 3-for-2 (1.5x) is invisible — the discontinuity threshold of 2x is derived
from the largest trading move in the record (1.49x) and cannot be lowered
without firing on trading. This is `CLAUDE.md` limitation (3), carried forward.

## Measured before switching it on

On a scratch book, deciding from 2026-11-16 to 2026-11-25:

* **one process against two**, cut on 2026-11-19 with an order in flight: the
  same 5 orders, 5 fills, final equity **100,660.83** in both;
* **a run takes about 9 seconds**, corpus history included;
* **`tradeit plan` from the book**, then the driver, per session: where the plan
  could run it agreed (2 buys on 11-23, nothing on 11-25). **It refused on 4 of
  7 sessions**, each because an order from the previous close was still in
  flight — the refusal added 2026-11-26, working. In an active book that is most
  days, so **the paper run's own record is the primary account of what the
  book did**; the plan is a check on it, not a substitute.

## Also changed, because the forward book needed it

* **Tickers resolve per date in forward mode.** `paper_live_shape.py`'s
  `_universe` takes each ticker's *earliest* alias, which is the rule that once
  resolved DIS to a security with no prices in the window. Forward mode uses
  `tradeit.decide.resolve_universe`, which resolves as of the session and
  refuses a ticker two securities claim. **Historical mode is unchanged**, so
  every past paper measurement still reproduces; its rule is recorded here as a
  known defect rather than silently altered under them.
* `pairwise_correlations` takes anything with `bars()`, so the plan measures
  correlation on spliced data by the same function.

## Not done

* **No snapshot of the paper book** is taken before each night, as the forward
  record has. The book is re-derivable from the records and the code; the
  records are what is snapshotted.
* **Day and Retirement have no paper book.** Day has no corpus (ADR-0030);
  Retirement has no declared strategy.
