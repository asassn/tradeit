# UI overhaul — 2026-12-08

**Asked by the owner:** *"I have no idea what this application does just from
10 seconds of navigating throughout all the sections. Do a full analysis, get
the right plugins and overhaul it."*

## How the interface was designed until now

* **2026-11-17:** built from scratch under
  [ADR-0037](adr/0037-the-interface-is-designed-before-its-pages.md). No design
  plugin was used. The tokens, colour palette and type scale were
  hand-written and validated for contrast.
* **2026-11-28:** reorganised around the five journeys (Today, Opportunities,
  a stock, Strategies, Ask). One review pass with the **Dashboard Design**
  plugin (UXKIN), whose findings were all fixed
  ([`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md)). The UXKIN
  reference library was never connected; it needs a sign-in.
* **2026-12-08 (this pass):** Dashboard Design's review and layout skills,
  applied to every screen rendered on the real paper book, at 1440 px and
  375 px. Two Anthropic plugins were recommended to install alongside it:
  **frontend-design**, for visual craft, and **Design**, for critique and UX
  copy. Each loads only in a session started after it is installed.

## What a newcomer sees in ten seconds (measured, real book, 7 Dec close)

| Screen | First view | Problem |
|---|---|---|
| Today | "swing-paper", five tiles (Equity, Holding every stock instead, Cash, Drawdown, Heat), an orange "Unproven strategy" line | No sentence says what TradeIt is or does. The one comparison that answers "is it working" (the book +0.1% against holding every stock −1.1%) is split across a tile and a chart legend. "Heat" and "Drawdown" are trade jargon. |
| Opportunities | An orange "no proven edge (ADR-0040)" line, then three horizon boxes, two of which say "Not running" | Two-thirds of the first row is about what does not exist. A document code sits in user copy. |
| Stocks | "41,698 securities, 20,124 ticker intervals" and "Press ⌘K" | A dead end: database counts and a keyboard shortcut, with nothing to click. |
| Strategies | The three horizon boxes again, then a dense evidence card | Readable once you know the vocabulary. The page never says what a strategy is in this app. |
| Ask | Good. A question, numbered answers, each with its source | Its purpose is only clear once you are already on the page. |
| Under the hood (7 items) | Strategy runs, Walk-forward, Horizons, Decisions, Data and capture, What-if plan, Not yet produced | Seven of the rail's twelve items are audit tools. Four of them showed warnings or "not computed" on the record attached. "Not yet produced" is a menu item for features that do not exist. |
| Phone | The primary nav is a sideways-scrolling strip of tabs at the top; the five tiles take the whole first screen | No fixed navigation; the scorecard is below the fold. |

## Findings, most harmful first

**Must fix**

1. **The purpose is never stated.** Not one screen says "this is a practice
   portfolio that an automated strategy manages every evening, with fake
   money". *Fix:* the shell carries a one-line description of the product,
   and Today opens with two sentences on what it is and what it did.
2. **The scorecard is not on top.** The owner's target (ADR-0042) is the
   market's return with smaller losses, so the first numbers must be
   **return and worst fall for this portfolio, beside holding every stock it
   could choose from, over the same days**. *Fix:* a two-row scorecard heads
   Today, worded as a comparison and never as "beating" anything.
3. **The menu is organised for an auditor.** *Fix:* five primary items, each
   with a one-line description in the rail. The seven audit screens fold
   into one collapsed "System" group, and "Not yet produced" becomes
   "Roadmap", inside it. Nothing is deleted.
4. **Warnings shout.** Orange is the colour for a broken limit, yet the
   standing "unproven strategy" caveat used it on every page, so it stopped
   meaning anything. *Fix:* a calm, consistent "practice money · unproven
   strategy" note, with orange kept for real breaches.

**Should fix**

5. **Jargon in labels.** *Fix:* "Heat" becomes "At risk if every stop is
   hit", "Drawdown" becomes "Fall from peak", and "swing-paper" shows as
   "Swing portfolio (practice)". Document codes move out of user copy.
6. **"Not running" boxes crowd every page.** *Fix:* Swing gets the full
   width, and Day and Retirement collapse to one line saying they are not
   running yet, and why.
7. **Stocks is a dead end.** *Fix:* a real search field, plus the stocks the
   portfolio holds and those closest to a buy signal, one click each.
8. **Phone navigation.** *Fix:* a fixed bottom tab bar for the five primary
   areas.

**Nice to have**

9. Page intros: one plain sentence under each title saying what the page is
   for.

## What does not change

Every number, source line and stated absence stays. The interface still
cannot place an order, and still never prints a verdict (ADR-0035, ADR-0036).
This pass changes what is said first and what is hidden, not what is true.

## Done in this pass, checked rendered on the real book (7 Dec close)

| Finding | Done |
|---|---|
| 1. Purpose never stated | The rail says *"Practice portfolio, run by rules"* under the name. Today opens with two sentences on what TradeIt does with the $100,000 and what it never does. |
| 2. Scorecard not on top | Today's first figures are now return and worst fall, for the portfolio and for holding every stock, since its first close (+0.1% / −0.2% against −1.1% / −2.1% on 7 Dec). Beside them: the aim (ADR-0042), and that seven days is too few to judge. |
| 3. Menu organised for an auditor | Five areas, each with a one-line description. The seven audit screens fold into *System*, which opens by itself when you are on one of them. "Not yet produced" is now *Roadmap*. |
| 4. Warnings shout | The standing caveats are now a quiet grey note that links to the evidence. Orange is kept for breaches and stale data. |
| 5. Jargon | "Heat" became *At risk if every stop is hit*, "Drawdown" *Fall from its peak*, and "swing-paper" *Swing portfolio* with a *practice money* tag. Decision-record numbers are removed from on-screen sentences, and only there (`lib/plain.ts`). |
| 6. "Not running" boxes | One line under the running horizon on Opportunities, Strategies and every stock page. Each idle horizon still keeps its name and its reason. |
| 7. Stocks a dead end | A search field, plus *In the portfolio* and *Nearest a buy signal*, each row linking to the stock's page. |
| 8. Phone navigation | A fixed bottom bar for the five areas. The scorecard is visible without scrolling at 375 px. |
| 9. Page intros | Today, Opportunities, Stocks and Strategies each say what they are for. |

**Still open after the first pass** (the first three were closed by the
visual pass below):

* Ask's intro.
* The stock page still labels the book "swing-paper" inside its Swing panel.
* The System screens are unchanged inside.
* A second look once **frontend-design** is installed, which the owner can do from the plugin card. Its visual pass, covering type, colour and spacing, was not attempted here, because this pass was about meaning.

## Visual pass, same day, after frontend-design was installed

The owner installed the plugin and said go ahead. Its guidance was applied
from its own instructions file, because a plugin installed mid-session is not
loaded as a skill until the next one.

**The brief, as the plugin asks for it.** The subject is a practice portfolio
run by fixed rules and reported against holding every stock. The reader is
the owner, often on a phone. The page's job is to answer *is it working, what
did it do, and why*.

**What read as generated.** Measured against the plugin's list of tells:

* a near-black page with one bright mint accent;
* identical rounded cards for every block, each with a rule under its title;
* tracked capitals above every figure and table column (VALUE, RETURN, SYSTEM);
* counts joined with middle dots ("Holds · 4");
* half the wordmark tinted in the accent;
* the four tiles were the default *big number, small label* treatment.

**The plan, and the one place it spends boldness.**

| | Decision | Rejected, and why |
|---|---|---|
| Colour | Graphite planes, cool not warm. Light: page `#f2f4f3`, surface `#fbfcfc`. Dark: page `#111416`, surface `#181c1f`. The accent and every data colour are unchanged. | Re-hueing the accent: it marks *current*, and that has not changed. A cream page: the commonest generated background. |
| Type | Two system families with two jobs. The sans carries figures and controls. The serif carries the sentences that explain: page titles, Today's opening paragraph, the scorecard's heading and the History heading. Still no webfont. | One sans for everything, which read as every other dashboard. A downloaded display face: the page must work with no network. |
| Labels | Sentence case at caption size everywhere. Counts are a quiet figure beside the title. Meta lines use commas. | Keeping capitals "for scanning": they are slower to read, not faster. |
| Structure | The four tiles become one strip of figures divided by rules, because they are readings of one portfolio. Cards lose the rule under their titles. | Removing all cards: tables and lists people act on still need an edge. |
| **The bold element** | The scorecard leaves its card and sits on the page between rules. It is a head-to-head: each figure is large, with a bar beneath. Returns run either side of a zero mark, and falls run from zero. Both rows of a measure share one scale, so lengths compare. The portfolio is drawn in its chart colour (series 1) and holding every stock in grey, as in the chart, so one colour means one thing across the screen. | A verdict colour (green when ahead): the interface never prints a verdict (ADR-0035). |

**Contrast, re-measured on the new planes (WCAG ratio):**

* Ink levels are at least 5.2:1 on every plane in both themes.
* Every series slot is within 0.06 of the contrast it was validated at.
* The three light-mode slots already below 3:1 keep their documented obligation in `tokens.css`.

**Closed from the list above:**

* Ask now says what to do there.
* The stock page says *In the swing portfolio*.
* Card counts and the new type apply to the System screens too, though their content is otherwise unchanged.

**Checked rendered on the real book, 8 Dec close:**

* Today, Opportunities, Stocks, Strategies and Ask, at desktop width and at 375 px;
* Today in both light and dark;
* no console errors.

**Still open:**

* The System screens' content. *(Closed 2026-12-15, below.)*
* The chart card's heading repeats the scorecard's start date.

## The System screens, 2026-12-15

The owner asked for the System screens to be overhauled too. Looking at them on
real data, the layout was the smaller problem.

**What was wrong with what they said:**

* **The preview was reading a superseded file.** It served
  `decision_record.sqlite`, the October 2015-2016 run, rather than the
  2003-2019 re-run with the trailing stop working, which the runbook had named
  since 6 December. Data and capture printed the file's path and nothing said
  it was the wrong one.
* **Walk-forward was empty by construction.** The yearly tests and the
  decisions are in different files and the dashboard opened one. Whichever it
  was given, the other half read as never run. `--walkforward` now attaches the
  yearly tests beside `--record`, and the runbook passes both.
* **Decisions called every day unrecorded.** A red box on all of them said no
  executions had been written. An order decided at one close fills at the next
  open, and the screen looked for fills on the day of the decision. Each order
  now carries its own fills. `reconstruct` still reports `executions` missing
  for that reason; it was left alone, because it answers for one session and
  other callers read it.
* **Horizons was always one column of "unrecorded"** for the same reason as the
  first: that file predates the horizon column.
* **The Roadmap had gone stale**: it said no strategy had ever been stored,
  beside a Strategies screen showing one.

**Seven screens became five.**

| Now | Was | Answers |
|---|---|---|
| Backtests | Strategy runs, Walk-forward | How did the rules do on past prices? |
| Past decisions | Decisions, Horizons | What did a backtest do, by day or by stock? |
| What-if plan | What-if plan | What would the rules do with holdings I write down? |
| Data health | Data and capture | Are the prices up to date? |
| Roadmap | Roadmap | What is built but waiting, and on what? |

Old addresses still land on the screen that took their content.

**The design.** Each screen opens on its answer: one serif sentence, worked out
from the data, before any figure. The one drawn element is on Backtests, a pair
of bars for each year from 2006 to 2018 either side of a zero line, opening on
the worst year. It replaces a table of ratios that hid which years lost money.

| Decision | Rejected, and why |
|---|---|
| Both bars in the portfolio's blue, at two strengths | Green and red: which side of the line a bar falls on already says it, and colour would read as a verdict (ADR-0035). |
| "13 of 23 tests", followed by "13 separate years, each tested twice" | The count alone, which reads as 23 independent tests. |
| The mean kept in the folded notes beside its explanation | On the page: it reads 38.69 on this record (ADR-0038). |
| A day as a list of stocks, each with what became of it | Four tables joined by an id such as `#3341`. |
| A stock with no order and no refusal says the reason is unknown | Leaving it out, or a page-wide warning: the silence belongs to that stock. |
| What-if plan says when it is planning the shipped example | Showing six holdings the owner does not own with no word that they are examples. |

**Two faults found on the way, in every screen:** a new screen opened wherever
the last one had been scrolled to, and phones had no link to System at all.
Each screen now opens at its top, and the phone's brand line links to a System
page listing the five.

**Still open:** days on which a backtest only sold are not in Past decisions'
list, because the list is built from buy signals.

## Retirement on every screen, 2026-12-15

Two Retirement paper books began deciding on 14 December
([`prereg/RETIREMENT_PAPER_2026-12-12.md`](prereg/RETIREMENT_PAPER_2026-12-12.md))
and only Today showed them. Opportunities and every stock page listed Retirement
under *Not running yet* with the reason "running on paper". The owner asked for
them to be brought to the other screens.

**They are not a second Swing.** Swing reads every stock every night against a
line. Retirement draws a random fifth of the eligible stocks every 63 trading
days and reads nothing between draws, so it has no signal, no nearness and no
nightly reading. Each screen says what the record holds instead:

| Screen | Retirement's side |
|---|---|
| Opportunities | The last draw: how many were drawn, who was bought and what became of each, who was passed over and by which limit, and the date of the next draw. The yardstick's outcome sits in the same row, so a stock one portfolio has sold and the other still holds is the stop-loss at work. |
| Ask | A switch between the three portfolios, each answering from its own file. |
| Strategies | The rules, the evidence for and against in both decades, and that it stands at Draft: the registration promotes nothing, and the first gate fails on intraday settings the rules never read. |
| Stock pages | Whether the last draw picked the stock and what each portfolio did, with "cannot be drawn" kept apart from "was not drawn". |

**A stop that cannot fire is no longer shown as one.** The yardstick never sells
on price, but the sizer needs a stop to size with, so its record holds one for
every purchase and nightly rows in which it "moves": 118 over 100 replayed
sessions. From its first holding Today would have shown it a stop column and an
*at risk if every stop is hit* figure. Both now say it has none, and Ask says
the figure only sized the purchase. The record is unchanged.

**An unknown portfolio is a 404**, not an answer from the first book.

| Decision | Rejected, and why |
|---|---|
| A switch between horizons on Opportunities and Strategies | Both on one page: they are separate portfolios with separate rules, and a mixed page reads as one view of the market. |
| The Retirement strategy defined beside its constants | Adding it to the builder's library, whose definitions are all crossovers: it would need two averages it does not have. |
| A stock left out of a draw is reported as left out, with whether it qualified listed as not recorded | "Not eligible", which the record cannot support. |

**Checked** on the real books, which had one session and nothing filled, and on
both books replayed over 15 April to 4 September 2026 into scratch files, which
gave two draws, partial sales and every kind of exit. The replay is not in
the repository and is not evidence of anything about returns.
