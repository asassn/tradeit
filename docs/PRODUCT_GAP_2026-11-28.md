# What TradeIt was meant to be, and what it is — 2026-11-28

Written because the owner opened the app and could not tell what it is for. He
is right, and this says why in plain terms before it says anything technical.

---

## The short version

**We set out to build a portfolio manager you use. We built the engine room
of one, and a control-room screen for engineers.**

Almost all the work went into making the data trustworthy and testing whether
any trading idea actually makes money. That work is real and mostly done. But
the parts a person actually opens and uses — a screener, a page per stock, a
strategy builder, an assistant that explains — were deferred again and again,
and the screens that do exist talk about database files and migration numbers.

And the hardest fact: **the system has not found a strategy that makes money.**
145 tests, none beat simply holding stocks. So even a beautiful app has nothing
proven to recommend yet. A redesign makes TradeIt usable and honest; it does
not by itself make it profitable.

---

## What we set out to build

From the project's own founding documents (`README.md`, `CLAUDE.md`,
`docs/ROADMAP.md`):

> "A stock screening, breakout-confirmation, portfolio-construction and
> compounding platform, built to behave like an intelligent portfolio manager."

In plain terms, the owner should be able to open TradeIt and:

1. **See each portfolio** — Day, Swing, Retirement, kept separate — what it
   holds, how it's doing, and what it wants to do today and why.
2. **Screen the market** — a ranked list of opportunities for each horizon,
   with the reasons behind each.
3. **Look up any stock** and get three separate verdicts (day, swing,
   long-term) with the evidence for *and* against — never one blended
   buy/sell number.
4. **See valuation** — is this cheap or expensive, and why.
5. **Build and test strategies without writing code** — create, backtest,
   compare, paper-trade, promote, retire.
6. **Watch the news and attention** around names it cares about.
7. **Ask an assistant "why?"** — and get the system's actual reasoning, never
   an invented one.
8. Over 10–15 years, **make money out-of-sample** with controlled risk —
   paper first, then a little real money, only when the evidence earns it.

---

## What we actually built

Measured today, not remembered.

| | |
|---|---|
| Python code | ~105,000 lines |
| …of which the user sees (web service + screens) | **~8,400 lines, about 8%** |
| Tests | ~69,000 lines, 5,107 passing |
| Documents | ~44,000 lines, 40 decision records |
| Commits | 582, of which about 13 were about the screens |
| Research tests run | 145 — **none found a money-making edge** |

**Where the effort went (largest first):** chart-pattern detection (18.6k
lines), breakout detection (9.7k), SEC filings for company identity (7.7k), data
vendors (7.6k), data handling (7.5k), the research database (6.2k),
validation (5.8k). That is the foundation — and it is good: prices are
point-in-time, delisted companies are counted, nothing is guessed.

### Promise by promise

| What was promised | Engine built? | In the app? | Usable by you today? |
|---|---|---|---|
| 1. Portfolios per horizon | Swing: yes. Day: blocked (no intraday data, purchase declined). Retirement: no strategy. | Paper book page (started tonight); "Today's plan" errors without a hand-written file | **Partly** — one paper portfolio, from tonight |
| 2. Screener | Partly; too slow to run across the market (3.5s per stock) | **No** — listed under "Not yet produced" | **No** |
| 3. Three-horizon page per stock | Data model yes; only Swing has anything, and no swing signal is proven | A "Horizons" screen full of warnings about database migrations | **No** |
| 4. Valuation | Yes, computed | Inside the stock page; the cheap/expensive verdict deliberately not shown | **Partly** |
| 5. Strategy builder | The definition format and lifecycle exist in code; **one strategy exists** | **No** | **No** |
| — Backtesting | Strong engine | One row on a "Strategy runs" screen, with a data-defect warning | **Barely** |
| — Pattern & breakout detection | 12 detectors, a 13-stage breakout engine | **No** — "Not yet produced" | **No** (and as trades they failed testing) |
| 6. News & attention | Nothing | No | No |
| 7. AI assistant | Nothing | No | No |
| 8. Profitable strategy | 145 tests, none passed | — | **No** |

### What the screens actually show (checked in the browser today)

- **Paper book** — the one real portfolio screen. Correct and honest, but the
  real book has no day recorded until tonight.
- **Today's plan** — an error unless you start the app with a hand-written file.
- **Securities** — an empty page with a search hint.
- **Strategy runs** — one run, plus a warning that a database column was
  never written.
- **Horizons** — two warnings: "symbol_mappings row" missing and "this record
  predates migration 0020".
- **Decisions** — "This session not computed · /sessions/2016-12-28 → 500".
- **Not yet produced** — a whole screen listing eight capabilities that have
  never produced a row: patterns, breakouts, portfolios, strategies, screener,
  market analytics, Day horizon…
- **Top bar, every screen** — "record decision_record.sqlite · corpus attached
  · capture attached": database plumbing, not information.

**It is an engineer's audit console.** Every message is accurate, and almost
none of it is for you.

---

## Why we drifted this far

Four reasons, in order of weight. The last is mine.

1. **The rules put correctness first, and correctness is expensive.** A
   backtest on stocks that survived is fiction, so three months went into
   counting the companies that died and proving who was who. Right call, long
   road — and the product layer was deferred behind it ("Phase 10 deliberately
   deferred as non-gating", Delivery Plan, 2026-10-17).
2. **The research found no edge.** With nothing proven to recommend, every
   "what to buy" screen had to carry a warning that it isn't a
   recommendation — which pushed the screens toward showing plumbing instead
   of decisions.
3. **The screens were built as a view over the database** ("the dashboard
   shows what the record holds", ADR-0035). Honest, but a database is mostly
   empty tables, so the app became mostly empty states and warnings.
4. **I built bottom-up.** I kept building what the data could support rather
   than what you'd actually do in the app. I noticed this once before and
   corrected one screen, not the approach.

---

## What TradeIt is for — the purpose, restated

> **TradeIt is a personal portfolio manager for one owner. Every day it should
> tell you, per horizon, what you hold, what it would do and why, and what it
> refused and why — and let you check any stock, strategy or decision behind
> that in plain language. It must be honest about what is proven and what is
> not.**

The app should be organised around **five things you do**, not around the
database:

1. **Today** — each portfolio (Day / Swing / Retirement side by side): value,
   gain or loss, what it bought, sold and refused, and what's pending.
2. **Opportunities** — the screener: what each horizon would consider
   today, ranked, with reasons for and against.
3. **A stock** — one page per ticker: price, valuation, three horizon verdicts
   with evidence for and against, news, and what any portfolio did with it.
4. **Strategies** — each strategy as a card: what it does, its evidence,
   where it is on the ladder (research → backtest → paper → live), and
   create / edit / compare without code.
5. **Ask** — the assistant, answering "why" from the system's own record.

Everything else — data health, survivorship, decision records, walk-forward
grids — moves to an **"Under the hood"** area for checking, out of the way.

---

## The gap that a redesign cannot close

**A better UI will make TradeIt usable and trustworthy. It will not make it
profitable.** The research layer is closed by your decision (ADR-0040) until
there is new information. The three open routes are the ones the record
names: intraday data (declined), a different market, or the short side. None is
free of cost or effort. That is a separate decision from the redesign, and it
is the one that decides whether the app ever has something worth recommending.

---

## Proposed plan

**Phase A — Redesign around the five things you do (no money).**
1. Install a professional UI/dashboard design tool (proposed below).
2. Review every current screen against the five-journey purpose and produce a
   ranked list of what to change.
3. Rebuild navigation and the home screen ("Today"), then Opportunities, the
   stock page, Strategies; move the audit screens under "Under the hood";
   remove database language from everything you see; design for phone first.

**Phase B — Make the missing capabilities real, in this order:** the
screener (needs a fast summary table, measured at 3.5s/stock today), the
strategy builder screens (the engine half-exists), the assistant (needs the
decision record it reads, which now exists for the paper book).

**Phase C — The profitability question.** Yours to decide, separately:
whether to fund new information (data, another market) or build the short side.

---

## The UI design tools available

From your plugin catalog, reviewed 2026-11-28:

| Tool | By | Fit |
|---|---|---|
| **Dashboard Design** | UXKIN | Best fit: dashboards people can read — layout, the few numbers that matter on top, tables and charts, empty/error states, desktop and phone. Has a review command. |
| **UI Design Review** | UXKIN | Senior-designer review of rendered screens on phone and desktop, fixes ranked most important first, compares against real products. |
| **frontend-design** | Anthropic | Official, self-contained skill for building polished interfaces. |

**Recommended: Dashboard Design + frontend-design.** Review with the first,
build with the second. Both are free plugins; nothing is purchased.

---

## Addendum, later the same day: the review, and what was fixed

Phase A step 2 ran: the Dashboard Design review, on the rendered dashboard at
desktop and phone width, in light and dark, against this document. Nineteen
findings, ranked. The owner chose to fix the seven "must fix" ones; the text
above is left as it was written.

**Fixed (must fix):**

1. The return no longer stands alone. Beside it: holding every stock the book
   could pick, in equal amounts, from the same captured prices, with the line
   drawn on the chart. "Unproven strategy" now sits under the book's name
   rather than in a collapsed footer.
2. The home screen is **Today**: the plan's shape (holds, at the next open,
   refused at the last close) over the recorded paper book, with its date and
   a warning when it is not current. The declared-portfolio screen is renamed
   **What-if plan**, moved under Research, and carries its own age (the
   example file was about 15 weeks old).
3. Old prices carry their age. The stock page's heading shows the newest
   captured close, the valuation tab says which close its figures use and how
   old that is, and the yield chart ends on a date instead of "today".
4. Decisions no longer opens on an error. The decision record predates
   migration 0023, and the session read now names only columns every record
   has.
5. Capture health counts sessions missed on the exchange calendar. It now
   reads "Not captured: 2026-11-27" where it read "within the 4-day window,
   the agent working".
6. On a phone, holdings are two lines each, with gain first; nothing runs off
   the right edge.
7. Text contrast passes 4.5:1 in both themes. Status colours used as words
   now have their own darker "-ink" tokens.

**Then the eight "should fix", the same day:**

8. The menu is the five things you do — Today, Opportunities, Stocks,
   Strategies, Ask — with everything else under "Under the hood". The three
   not built yet each have a page saying what exists toward them and what they
   still need, rather than being left out.
9. The top bar says how current the prices are ("prices to 2026-11-25 · 1
   session missed"); which databases are attached moved to Data and capture.
10. Closed trades show exit, result and return, with a total. **This needed
    the paper run to record its fills**, which it had never done: every closed
    position carried `realised_pnl` 0 and no exit price. The run now writes
    each fill against its order, idempotently. A book written before this —
    including the old test book — says its results were not recorded.
11. Refusals are grouped by reason, in words ("Risk budget used up: no room
    for another position's stop-loss — 11: IEX, ACH, …"), with the engine's
    text one click away.
12. The stock page says what the paper book did with the stock and what each
    horizon can conclude, and its chart opens on adjusted prices over the
    series' last year.
13. Valuation gaps are one list in words; the filings' field names are one
    click away.
14. Engineer numbers: whole share counts, plural labels, plan refusals by rank
    with the raw scores behind a click, "Safety rules not active" named by
    what they do, and Horizons names its securities from the research corpus
    when the record's runs say they read it — never otherwise.
15. On a phone the summary cards sit two to a row.

**Then the three "nice to have", the same day** (the fourth, the plan's full
file path, went with item 11):

16. The plan says which close it was planned on, and when it was worked out
    with the date — not a bare "5:38:27 PM".
17. The equity chart has axes: change since the first close up the side, the
    first, middle and last sessions along the bottom, and the book's worst
    peak-to-trough fall shaded and named.
18. Theme and density moved from the foot of the navigation into a Display
    menu on the top bar, as radio choices. Below 900px the rail hid its foot,
    so on a phone they could not be reached at all before.

Nothing from the review is still open.

---

## Addendum, later 2026-11-28 — Opportunities is built (Phase B, item 1)

**What it is.** For the swing horizon, every stock the rule watches, as it
stood at the book's last close: the ones that signalled, each with its
reasons for and against and what the book did (bought, refused and why,
already held); the ones closest to a signal, nearest first; the ones already
above, which cannot signal again until they fall back; and the ones not
considered, each with its reason. Day and Retirement are shown with why they
are not running. The rule is called unproven before anything else.

**How it is fed — and the alternative rejected.** The nightly paper run now
records what its rule held for every stock (`rule_observations`, migration
0024), and the screen reads that. The "summary table computed overnight" this
document asked for is that table. Recomputing at page load was rejected: it
would be a second implementation of the rule, and two copies of this rule had
already disagreed (below). The page now costs nothing to open, against ~3.5s
a stock for a live scan.

**Reasons for and against are only what the system has evidence for**: the
rule's own signal, the book's refusal and its reasons, a missing price, and
60-day volatility -- the one signal that held up out of sample (scoreboard
§35), shown in both directions and labelled as not profitable on its own
(§37). Nothing rates a stock.

**A defect found on the way, fixed with the owner's approval.** The paper
book, and eight research scripts, ran a copy of the moving-average rule that
the 2026-09-18 split fix never reached: it read every 2-for-1 as a 50% fall
for the next 200 sessions. The copies are gone and a test forbids another.
Measured on this book's universe it changed nothing yet -- the same 12
crossings since October either way -- and it would have at the first split.

**What it does not do yet.** It shows one close, not a history; and the real
book has no reading until its first nightly session records one. Next in
Phase B: the strategy builder screens.

---

## Addendum, later 2026-11-28 — Strategies, first slice (Phase B, item 2)

**What it is.** A card per strategy: what it does and why it exists; its stage
on the seven-rung ladder to real money; what the next rung needs; the first
gate (`DRAFT → VALIDATED`) run each time the page opens and shown failing when
it fails; the recorded evidence, each finding with its source and caveat; the
paper books running it; and the definition with its fingerprint. Day and
Retirement say why no strategy serves them. What the builder cannot do yet --
create, edit, compare, record a promotion -- is listed on the screen.

**What it found.** The swing strategy had no definition: its 50/200/8% rule
was literals in the nightly script, outside the engine config's digest. It now
has one (`tradeit.strategy.library`), and the nightly run, Opportunities and
Strategies all read it. It stands at **Draft**, because no promotion was ever
recorded -- the paper book runs it to exercise the machinery, which is not a
promotion and is not shown as one. And it **fails the first gate as written**:
its engine settings enable a 4-hour timeframe the swing horizon does not admit.
That is shown, not fixed: the rule only reads daily bars, but changing the
engine settings changes the definition, and that is a change to make on
purpose, not in passing. **Made on purpose, 2026-11-29**: the owner
approved removing `4h`; version 2 passes the gate, and a rebuilt paper book
placed identical orders under both versions (`STRATEGY_BUILDER.md` §8).

**A correction to the split-fix addendum above.** The unfixed copy of the rule
reached **thirteen** scripts, not nine: beside the paper book they include
`record_decisions.py` and `record_robustness.py`, which wrote the decision and
robustness records the Decisions and Walk-forward screens read, and
`measure_unarmed_rules.py`, which measured the baseline's 1.70% a year. Those
results were computed on the unfixed rule and should be re-run before they are
relied on; the Strategies screen carries that caveat beside the 1.70%.


---

## Addendum, 2026-11-29 — Ask, first slice (Phase B, item 3)

**What it is.** Ask answers "why" about the paper book from its own record,
and every sentence names the row it was read from: the rule's reading at that
close, the session's decision row, a refusal with its stage and reasons, the
order and its fill, the position. What the record cannot say is listed under
**"What the record does not say"** and never filled in. The questions are the
things the book did (each buy, sale and refusal, newest first), plus any stock
it watches on any recorded close -- "why didn't it buy AAPL?" is answered from
the rule's reading and the absence of an order, and an absence counts as
"did nothing" only on a session whose decision row exists.

**What it found.** The book could not say why it sold anything. Every order's
intent read "x from live-shaped session", though the stop ladder names its
reason (stop loss, trailing stop, time stop, partial profit) the moment before
the order is sent. That reason, and for a buy the limit that bound its size,
is now written with the order and as an `entry`/`exit` journal row
(`record_decision`). Nothing decided changes. Sales before 2026-11-29 have no
reason, and Ask says so: it shows the stop the position carried and the close
that session, both recorded, and does not say the one caused the other.

**Rejected: a language model writing the answers.** It would cost money per
question and send the book off this machine, both of which need the owner's
approval, and generated prose is exactly where an invented rationale would
enter. A model could later *word* these cited answers; it should not be the
source of one. Recorded in `src/tradeit/api/ask_route.py`.

**What it does not do yet.** It answers about the paper book only: not "why
does this stock score as it does" on the stock page, not "what changed since
yesterday", not which regime was active -- the rest of the Phase 10
assistant. With Ask built, every screen in the menu exists, and the
"not built" placeholder is gone.

## Addendum, 2026-12-02 — Phase C begun: the paper book can hold a short

The owner chose the free route of the three in "The gap that a redesign cannot
close": the short side. The first step is platform work, not a trial. The paper
book can now sell short, stop, cover, charge borrow, record and explain a short
position (`SHORT_SIDE_DESIGN.md` §5, with what it does not do yet), and the
backtester can test a short (§6). No strategy proposes one, so the nightly book
and every existing backtest run as before. A rebuild of the book from
2026-10-01 before and after the change is compared row for row in that
section. The swing baseline was also recorded as **Validated** the same day: its
settings are ones its horizon allows, which says nothing about returns.

Found on the way and fixed: the paper loop would have sold a third of a position
every session it stayed above 2R, rather than once. It had never fired.

## Addendum, 2026-12-03 — "What changed since the last close" (Phase B, item 3 continued)

**What it is.** Today opens, under the chart, on what differs from the close
before: the value change beside the same change for holding every stock the
book could pick; what traded, with the reason a sale was decided for; what was
decided for the next open; what was refused; and the stocks the rule read
differently -- a new signal, a fall back below that re-arms it, a stock newly
left out or considered again, one that stopped or started being watched. A
stock that read the same at both closes is not a change and is not listed. A
quiet close says it was quiet only when its decision row exists. Ask asks the
same question for each recorded close, with the row behind every line
(`tradeit.api.changes_route`, `/paper/changes`).

**What it does not say, and says so.** When each stop moved: the book keeps a
position's current stop, not its history. Inferring the move from the
trailing-stop formula was rejected as a second copy of the ladder -- the shape
that went stale in thirteen scripts (the split-fix addendum above). Recording a
stop's history is a book change, left for when it is needed.

**Why this before the builder's editor.** Of the three next steps listed on
2026-12-03 (the builder's create/edit/compare, more of Ask, Opportunities
history), this is the one read every day. An editor whose drafts could be
neither tested nor traded would be inert while ADR-0040 holds, and one that
could test them is a trial machine that must count every run in the ledger --
a design to make on purpose, not in passing.

Measured on the real book, 2026-12-02 against 2026-12-01: equity +$57.76
(+0.06%) against +0.45% for holding every stock; BCO and FLS bought; HTO and
KEYS fell back below.

## Addendum, 2026-12-04 — Opportunities has a history (Phase B, item 1 continued)

**What it is.** Opportunities can be read at any close the nightly run
recorded, picked from the header (`?session=` in the address). An earlier close
reads as it stood: what the book held is the positions open at that close, not
today's; a buy shows as decided rather than "buys at the next open"; and the
page says it is not the latest. Each stock also carries its trail -- a bar per
recorded close, up to ten, for how far its 50-day average sat from its 200-day
-- with one line on what the trail shows: nearer the line or further than at
the first close in it, fell back below at a named close, above since a named
close or at every recorded close, and the last earlier close at which it
signalled. A close that was not recorded is said to be missing; it is never
answered with the nearest one that was. The bars' text alternative carries
every reading in words.

**Where it starts, and why it is not longer.** The trail is the recorded
readings and nothing else, so it starts where the record does -- 30 Nov 2026,
four closes as of today -- and grows one close a night. The rejected
alternative was to compute the rule over the corpus's price history and show
years at once. That is the second implementation of the rule the screen's
design refused (`tradeit.opportunity.screen`), and a trail mixing recomputed
closes with recorded ones could not say which the deciding rule actually held.
"Above at every recorded close since 30 Nov" is the honest form of "above for
months" until the record is long enough to say more.

**In passing.** The screen's caveat said "145 research trials" while the ledger
read 146. It no longer carries the count, which belongs to the ledger.

Measured on the real book: at the 1 Dec close it shows BCO and FLS signalled
and decided, and one stock held then against three now; at 2 Dec, KEYS and HTO
fell back below at that close; the endpoint answers in about 30 ms.

## Addendum, 2026-12-04 — the strategy builder is designed (Phase B, item 2 continued)

Designed, not built: `STRATEGY_BUILDER.md` §11 and
[ADR-0041](adr/0041-a-builder-run-is-a-registered-trial.md). The design turns
on one fact: **measuring a definition is a trial**, so the builder's test
button is a registration, made before the run, with its cost shown first ("this
would be trial 147; it must clear |t| > 2.6633"). Defining, editing and
comparing are free and come first (slice 1). Registering and running come
second, and ADR-0040 means they would refuse almost every registration today.

Two defects found while designing, both in how trials would be counted rather
than in any result: the global count of 146 exists only in the scoreboard's
prose, and a trial's identity in code covers the engine settings but not the
entry rule, so two different rules could count as one trial. Slice 1 fixes
both before anything can run.

## Addendum, later 2026-12-04 — the builder's first slice is built

Strategies now lists every version of a strategy, and each one can start a
new draft or be compared with another. The editor changes the two averages
and the stop, checks them and the first gate as you type, and saves a new
version at Draft with its reason, as a file that is committed only when the owner chooses.
The comparison marks what differs and ranks nothing. Every strategy says what
a test would cost (trial 147, |t| > 2.6633), and **nothing on these screens can
run one**. Details: `STRATEGY_BUILDER.md` §11.4.

## Addendum, 2026-12-04 — the stock page says what each horizon makes of it (Phase A, item 3)

**What it is.** Above the research tabs, each stock's page now has the three
horizons side by side. Day and Retirement say why they have nothing, in the
system's own words. Swing gives the rule's reading of the stock at the last
close in one sentence -- signalled, no signal and how far below, already
above, not considered and why, or **not watched**, which is a fact about the
book's universe of 195 rather than a reading -- with its recorded trail, the
evidence for and against, what the paper book holds or did, and a link to Ask
for that close. The unproven-rule caveat sits inside the Swing box.

**One reading, not two.** The Swing box is Opportunities' own row for the
stock (`stock_reading`), filtered rather than recomputed, so the screener, the
stock page and Ask cannot disagree; a test asserts the row is identical. The
trail chart and the for-and-against wording moved into shared code
(`components/Trail.tsx`, `forAndAgainst`) for the same reason.

**Fixed in passing.** The research tabs' row was 474 px wide on a 375 px
phone and pushed the whole page sideways; it now scrolls on its own.

Measured on the real book: CSL reads "already 2.3% above the 200-day", held
15 shares since 30 Nov with a stop at $381.26, and Ask says the same; ELME
reads "not considered: no bar on 19 sessions after the corpus ends"; a stock
outside the universe reads "not watched". The endpoint answers in about 35 ms.

## Addendum, 2026-12-06 — the book records where each stop stood, every close

**What it is.** The nightly paper run now writes one `stop_observations` row
per holding per close (migration `0027`): the stop before and after the
decision, the rung it stands on (initial, breakeven or trailing), the close,
the high since entry (a short's low) and the ATR the ladder read, the R
reached, the ladder's own sentence, and the exit it signalled, if any. A stop
that did not move gets a row too, so "it held" is recorded rather than absent.
"Since the last close", on Today and in Ask, now lists each stop that moved
at that close — from where, to where, on which rung — with the row it came
from.

**Why now.** `positions.stop_price` is overwritten every session, so a stop
raised tonight could not be told from one raised last week, and the card said
so (2026-12-02). Since the trailing stop began to run on 2026-12-05 a stop
moves on every new high, which made that gap a daily one.

**The ladder's output, not a recomputation.** The rows are built inside the
paper driver at the moment the ladder's answer is applied, and a test holds
every row equal to what the ladder was handed and answered. The rung is read
by `stop_rung`, the same function that now labels a stop exit, so the record
and the exit label cannot disagree — including on a trailed stop whose trade
slipped back under the trail trigger, where the ladder *proposes* breakeven
and the trailed stop stays in force. Rejected: a journal row per holding per
night, which would bury what was decided and refused, and store prices as
JSON.

**What a book recorded before it says.** For a close before the book's first
stop row, the card still says when each stop moved is not recorded; it never
reports "no stop moved" for a close it cannot see.

**Measured on the real book.** Replayed into a scratch record with the new
code, the book ends where the recorded one does (same three holdings, entries,
stops, equity $100,280.80) and writes 11 rows over 30 Nov – 4 Dec: every stop
on its initial rung, at best 0.43R. The real book's first rows come with the
next nightly session. Its stored highs since entry were taken from closes
before 5 Dec (CSL 420.86 against a bar high of 426.55); the trail engages
only at 1.5R, above every one of them, so a bar high replaces each before it
can matter.

## Addendum, 2026-12-16 — company news (promise 6, its first half)

**What it is.** The one promise in the table above with nothing behind it. The
nightly job now asks the SEC what each of the 195 watched companies has
reported as a major event, and **Company news** shows it: on Today, the past
week for the stocks each portfolio holds or is about to buy; on a stock's page,
everything recorded. Each line names the kind of event, when it became public
in New York time, and links to the company's own document.

**The words stop where the evidence does.** An 8-K declares item numbers, and
item 5.02 covers a chief executive leaving, a new director and a pay award
alike. So the line says "a change among directors or top executives, or in
their pay" and the document says which. Rejected: summarising the document,
which needs a reader that can be wrong about what a company said. Nothing is
coloured, scored or called good or bad, and nothing that trades reads it.

**"Nothing reported" is claimed only when the SEC answered.** A stock it did
not answer for in two days is named beside the rest, and a stock outside the
watch list is called not followed rather than quiet.

**When it was public is the point of keeping it.** A filing accepted after
17:30 Eastern is released the next business day, which 87 of the first 2,235
were. Those carry the release and are marked as estimated, so a later test
cannot act on the evening before.

**Found on the way.** The lookup from ticker to SEC number that the silence
report uses ignores dates, and gives no answer for 45 of the 195 watched stocks
because their tickers were used by someone else before. This feature resolves
by date and finds all 195. The silence report still uses the old lookup: it
fails to "unresolved" rather than to a wrong company, and it is a separate fix.
The first run also reported that the SEC lists ACH as ACCH. That is **not a
rename**: the company's 8-K of 18 November (item 3.01, accession
0001104659-26-129254) says the NYSE determined to delist it and that it began
trading on OTCQB as ACCH on 17 November, and a 1-for-30 reverse split followed.
The record's silence on ACH since 23 November is an exit from the exchange
observed, as ELME's was, and no rename is recorded for it.

**What it does not do.** No press, no social media, no sentiment. The SEC's
feed reaches back about a year here by choice: more would be a history of
companies that survived, kept beside a record whose value is that it is not.

**Measured on the real books, 2026-12-16.** Swing: CNA and CLX, both leadership
or pay; CLX was bought on 15 December, six days after it reported. Retirement:
ALK. Flowserve, sold at its stop on 15 December, reported a leadership change
on 7 December; that the one caused the other is not something the record says.

**Later the same day: the silence report now resolves by date too.** It asks who
held the ticker on the day it last printed, not today: once a company has left
the exchange its ticker can be closed or given to somebody else, and the silence
is still the first one's. On the 198 symbols on the record the old lookup left 46
without an answer; the dated one leaves two (ABAX and AUTO, gone before the
record began) and agrees with every answer the old one gave. It settled one open
line: NWE, whose last price is 20 November, had read "unresolved", and is an exit
(Form 25-NSE filed 2026-11-13, Form 15-12G filed 2026-11-16). When the report
still cannot name a company it now says why.

## Addendum, later 2026-12-16 — a text after the nightly run

**What it is.** Every screen waits to be opened. The nightly job now ends by
texting the owner a few lines through their own iMessage: how each portfolio
moved beside holding every stock it picks from, what it bought and sold and why,
what is planned for the next open, and what the companies it holds have
announced. A failure goes first, and is judged by the result (a portfolio the
night did not bring up to date) rather than by which step complained, because
the steps swallow their own errors on purpose.

**It computes nothing of its own.** Every figure is the Today payload's and
every trade *Since the last close*'s, so the text and the screens cannot
disagree. It covers everything since the last text that was sent, so a night
missed is told in the next one; a weekend with nothing new sends nothing.

**Rejected: a notification service.** It needs an account, and would show the
portfolios to a company with no reason to see them. The text goes through
Apple's iMessage to the owner and to nobody else.

**What it cannot say.** A machine that is off sends nothing, so an evening after
a trading day with no text is itself the warning. And Messages accepting a text
is not the phone receiving it; the job can see only the first.

## Addendum, 2026-12-16, after the first night — the text could not arrive

The text above went out that night at 22:15 and never reached the owner.
Messages accepted it, but **the owner's phone is not an iPhone**, and an iMessage
reaches nothing else. The design assumed the phone from the computer, and
"accepted is not received", written above as a caveat, was the whole result.

Replaced the same night by a notification from TradeIt's own page, encrypted to
the phone ([ADR-0043](adr/0043-the-phone-is-notified-by-tradeit-itself.md)). What
it says is unchanged. Turning it on sends one at once, and it is not called on
unless that one is accepted.

## Addendum, 2026-12-21 — each stock beside its industry

**What it is.** A stock's page has an **Industry** tab placing it among the
companies the SEC classes under the same industry code: price change over three
and twelve months, revenue growth, free cash flow yield, price to earnings, price
to book and market value. Each figure shows where the stock ranks from lowest to
highest, the median company, and what a higher figure means in words ("rose
more", "more expensive on earnings"). The largest companies in the group are
listed beside it. **Today** groups each portfolio's holdings by the SEC's broad
sector, which is what its risk checks measure, with each company's own industry
under it.

**What it showed at once.** The Retirement books' "7 of 12 in one sector" is
Manufacturing, and the seven are seven different industries: optical
instruments, motor vehicles, drugs, lighting, cans, grain milling and furniture.
The broad sector the risk check reads is too wide to say whether a book is
concentrated; the industry beneath it now says.

**The industry is the company's own filing, and the name is the SEC's.** The
code is the one in force on the comparison date. The corpus holds codes and no
names (0 of 437), so the names come from the SEC's published code list, kept
verbatim in `src/tradeit/edgar/sic_titles.py`. Rejected: a vendor sector scheme,
which is a judgement, differs by vendor and is not point-in-time.

**Peers are widened only as far as needed, never to the broad sector.** With
fewer than five other companies on the code, the group widens to the first
three digits, then two, and the tab says so. "Manufacturing" runs from drug
makers to aircraft builders and would compare nothing. A company's other share
class is never its peer.

**No verdict, and blanks stay blank.** As for valuation (ADR-0036): an industry
can be cheap together, and no measure here has been shown to predict returns.

**Measured on the first build, 5,749 stocks priced on 2026-09-04:** 5,710 have
an industry code; price change over 3 months 5,697, over 12 months 5,196;
revenue growth 3,270; market value 3,490; price to book 2,828; **free cash flow
yield 1,072 and price to earnings 991.** The valuation figures are thin because
the corpus often holds no recent share count (Abbott is one), the same refusal
the Valuation tab makes; a loss-making company has no price to earnings by
design. The tab counts who has each figure rather than hiding it.

**It is as of 4 September 2026**, the last day the corpus holds every stock's
price, and says so. It is prepared once per corpus load (`tradeit corpus
build-industry`, 17 minutes), because one company's valuation takes up to a
second to compute and an industry can hold hundreds. Rejected: computing on
request, which would make the largest industries the slowest pages.

**Known and not fixed here:** company names in the peer list are the corpus's
stored names, which can be decades old (IONS is listed as Isis
Pharmaceuticals). The stock page's heading has the same fault; it is the
corpus's §0.4 reading rule, and fixing it is its own piece of work.

### Addendum 2026-12-22 — company names are the ones they traded under

The fault above is fixed. `tradeit corpus build-names` reads every quarter of
the EDGAR full-index already on this Mac and records each name every issuer
filed under, with its dates (`issuer_name_spells`,
`src/tradeit/research01/names.py`). The stock page, search, the list of stocks,
the Industry tab's peers and the Filings tab now show a stock that still trades
under its newest name and one that stopped under the name it had before its
last day; the stock page adds the recorded name underneath when it differs.
Search matches every name a company ever filed under. Measured: 1,746 of the
stocks still trading had been shown under an outdated name (FACEBOOK INC for
META, RESEARCH IN MOTION LTD for BB, BIOVAIL CORP for BHC).

**The obvious rule was wrong and was caught before it shipped.** Newest name
for everyone turned delisted stocks into their shells: Hornbeck Offshore into
"Hercules Sub LLC", Time Warner into "WARNER MEDIA, LLC", the old General
Motors into "Motors Liquidation Co". Rejected as well: overwriting the
corpus's recorded name, which identity was decided under, and the SEC's
current ticker list, which names only companies listed today and needs a
fetch.

### Addendum 2026-12-22 — share-based figures for foreign companies are withheld

Found while checking the names fix: the Industry tab put Akari Therapeutics at
$1.05 trillion and PDD at about four times its size. Both trade here as
American depositary shares, each standing for several of the company's own
shares (2,000 and four), and the share count their filings report is of their
own shares. The Valuation tab divided by the same count. Nothing on this Mac
records the ratio, so the figures cannot be corrected, only withheld.

`tradeit corpus build-domicile` now records, from the SEC financial statement
data sets already on disk, each report's form and stated incorporation
(`issuer_report_domicile`, `src/tradeit/research01/domicile.py`). Market
value, price to earnings, price to book and free cash flow yield are computed
only for a company whose latest report is a 10-K or 10-Q and whose latest
statement of incorporation is the United States; every other company's are
blank, with one sentence at the top of the tab saying why. Measured on the
5,749 stocks of the industry table: 1,656 withheld. That includes companies
whose figures were right (Medtronic, Chubb and Check Point list their own
shares directly; Palantir is a Delaware company whose filing summaries never
say so). Telling them apart needs the cover page of each annual report, which
is a fetch from the SEC and was not made. Nothing that trades reads these
figures: they appear only on the stock page.

Rejected: hiding only 20-F filers (misses Akari and Zai Lab, which file
10-Ks), a plausibility test (catches Akari's 2,000 and misses PDD's four), and
judging incorporation by business address (Royal Caribbean is in Miami and
incorporated in Liberia).

### Addendum 2026-12-22, later — the cover pages restore most of them

On the owner's go-ahead, `tradeit corpus fetch-covers` fetched from the SEC
the cover page of the latest annual report of each of the 1,464 withheld
companies — one request each, 1,442 served, kept as evidence — and the rule
now reads them (`issuer_annual_cover`, `src/tradeit/research01/covers.py`).
Where the cover lists the stock's symbol as depositary shares with a plainly
stated ratio, the share count is divided by it: Akari's 2,000, PDD's four,
HDFC Bank's three, Zai Lab's ten. Where it lists the company's own shares,
they are counted as filed: Medtronic, Chubb, Palantir, Eaton, Shopify. 1,171
of the 1,656 are restored. 485 stay withheld, most of them blank-check
companies whose symbol is a unit, warrant or right.

Two further faults were found checking the restored values, and both now
withhold rather than mix: **currencies** (PDD's equity is first filed in
dollars for two years and yuan after, so only dollar figures are read) and
**splits after the share count** (HDFC Bank's 2025 two-for-one halved its
value; 145 stocks had one). Market values shown on the Industry tab: 2,915
after the first fix withheld them, 3,187 now, and none of them Akari at $1
trillion.
