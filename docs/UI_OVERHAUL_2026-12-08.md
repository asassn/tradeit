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

**Still open:**

* Ask's intro.
* The stock page still labels the book "swing-paper" inside its Swing panel.
* The System screens are unchanged inside.
* A second look once **frontend-design** is installed, which the owner can do from the plugin card. Its visual pass, covering type, colour and spacing, was not attempted here, because this pass was about meaning.
