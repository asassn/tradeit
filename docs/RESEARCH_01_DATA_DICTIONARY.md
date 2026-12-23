# `research-01` data dictionary

**Read this before querying the corpus.** It is written for someone — or some
tool — pointed at the file with no other context, and its purpose is to prevent
confident wrong answers rather than to list column names.

| | |
|---|---|
| file | `/Users/ericsasson/Documents/GitHub/tradeit/research01.sqlite` |
| format | SQLite 3, single file, no extensions required |
| size | 67.4 GB |
| tables | 71 declared, plus 4 views. Only a handful carry data; the rest are declared for later phases, and an empty one is not a broken one |
| self-describing | `select * from corpus_readme order by ordinal` — §0 lives inside the file |
| in git | **no** — `.gitignore` excludes it; only code and docs are pushed |

Everything here is measured from the file, not from memory. **When a new fact
about how to read this corpus is discovered, it belongs in this document** —
this is the guide book, and a convention that lives only in a commit message
will be rediscovered the hard way.

---

## 0. Ten ways this corpus will mislead you

Every one of these has produced a confident wrong answer during construction,
most of them mine. They are listed first because a reader who stops here has
still got the most important part.

**Five of the eight are now handled by the query views in §3a, and 0.5 has been
fixed outright.** They are still described here, because a view helps only a
caller who uses it and a raw `SELECT` still meets every trap below.

**This section also lives inside the database.** `select * from corpus_readme
order by ordinal` returns the same guidance, so a tool pointed at the file with
nothing beside it is not left guessing. The table is generated from the same
constants that build the views, so the two cannot drift apart.

### 0.1 Every trading day is stored **twice**

`security_price_facts.adjustment_basis` holds `raw` **and** `total` for the same
session — the vendor's unadjusted print and its split/dividend-adjusted one.

```sql
-- WRONG: reports double the real number of sessions
select count(*) from security_price_facts;
-- RIGHT
select count(*) from security_price_facts where adjustment_basis = 'raw';
```

This produced a measured "median density of 2.00 sessions per trading day",
which looked like a data-quality triumph and was an artefact of counting rows.

**Which basis to use:** `total` for returns and any cross-time comparison;
`raw` for reconstructing what a trader actually saw on the day. Never mix them
in one calculation.

### 0.1a `raw` is **not always** the unadjusted print

§0.1 describes `raw` as the vendor's unadjusted print. For EODHD's rows that is
true most of the time and not always. Measured 2026-09-14 at 533 randomly
sampled recorded splits whose ratio differs from 1 by more than 0.2, looking at
the `raw` close either side of the ex-date:

| what the EODHD `raw` close does at the split | splits | share |
|---|---|---|
| jumps by the split ratio — genuinely unadjusted | 347 | 65.1% |
| does not jump — **already split-adjusted** | 76 | 14.3% |
| ambiguous | 110 | 20.6% |

Worked examples, against Sharadar's printed close for the same session:

```
THQ   2012-07-06   raw 5.2000   printed 0.5200   (1-for-10 reverse split 2012-07-09)
VCI   1999-05-12   raw 38.0420  printed 57.0630  (3-for-2 split 1999-05-13)
```

**Why it matters.** `CorpusSessionData` trades `raw` and changes a holding's
share count when `security_corporate_action_facts` records a split. Where `raw`
is already split-adjusted **and** the split is recorded (VCI above), a position
held across the split is adjusted twice. Where the split is not recorded (THQ),
nothing is double-counted but every earlier price level is wrong — so a price
floor, a dollar-volume floor or a market capitalisation computed from those
bars is wrong too.

**Now handled by `price_series` and `CorpusSessionData` alike, 2026-09-15,**
through one function, `tradeit.research01.series.split_reading`, which classifies
every recorded split by `SplitEvidence`. Around the ex-date `raw` and `total` are
each judged on their own from up to five closes either side — *jumps* by the
ratio, *flat*, or *other* — because a first version that compared them in one
ratio assumed `total` is always adjusted, and it is not (BNCN's EODHD `total`
jumps at its 2005 5-for-4 while its `raw` is flat).

Only the two shapes that Sharadar's printed close confirmed every time act:

| raw / total | Sharadar's printed close says | read |
|---|---|---|
| jumps / flat | 36 of 36 the print | **split applied** |
| flat / flat | 33 of 33 already adjusted | **not applied again** — the double count |
| any other shape | mixed (e.g. flat / other: 9 print, 23 adjusted) | **prints before it withheld**, unless a recorded verdict settles it |
| too few closes on a side | — | applied as recorded |
| under 5% from 1 | — | applied as recorded |

Counts move as splits land. Measured 2026-09-16 over **14,068 recorded splits**,
after 1,807 arrived from Sharadar that EODHD did not have:

| | splits |
|---|---|
| applied — `raw` is the print | **8,895** |
| not applied — `raw` already carries it | **1,980** |
| contradicted — prints before it withheld | **1,172** |
| too few closes either side | 1,502 |
| under 5% from 1 | 519 |

**What the withholding costs (2026-09-16, after three arbitration passes):**
**1,029,023 raw prints (2.49%) across 798 securities** are not served before a
split still contradicted. They stay in the table, and `include_disputed=True` returns them.
Withheld *before* the split rather than after, so each series keeps its ending.

**A second vendor settles what the corpus's own prints cannot.**
`security_split_price_verdicts` holds one row per settled split — the verdict,
who decided it, the session compared and the three closes it rests on — written
by `scripts/research01_arbitrate_splits.py` from Sharadar's **printed** close.
`split_evidence` consults it **only where the prints contradict**: the two acting
shapes were right at 69 of 69 sampled splits, so a stored row cannot overturn
them. Measured over all 1,872 contradicted splits:

| outcome | splits |
|---|---|
| decided: raw is already adjusted | 648 |
| decided: raw is the print | 503 |
| no Sharadar series covering the ex-date | 546 |
| Sharadar shows no adjustment on that session, so it proves nothing | 205 |
| stored raw matches neither close | 274 |
| Sharadar has no bar that session | 83 |

**1,151 verdicts** stand over two passes -- the second run after Sharadar's own
splits landed, which created contradictions of their own. A split with no verdict
keeps withholding what precedes it.

**Landing a missing split can withhold data rather than release it, and that is
the honest direction.** The 1,807 splits Sharadar supplied included 393 the
prints then contradicted, taking withheld prints from 2.38% to 2.97% before the
second arbitration brought them back to 2.42%. Those series previously read as
clean because nobody had recorded their split at all.

**Not fixed: a split that was never recorded.** THQ's 1-for-10 of 2012-07-09 has
no row here, so nothing is double-counted, but its earlier `raw` levels are
already adjusted and a price floor or market capitalisation computed from them is
wrong. Rows with `source = 'sharadar-backfill'` are rebuilt from the printed close
and do not have this problem.

### 0.1b History before 1998 is **survivor-heavy**, and the corpus cannot say how badly

The corpus's earliest session is now **1990-01-02**. 2,484,305 of its prints
arrived on 2026-09-16 from Sharadar, extending 1,778 securities backwards to
wherever their own alias interval begins — 783,506 more bars were refused for
falling outside one.

**Those are survivors' prints.** The survivorship denominator holds no
exchange-listing evidence before roughly 2002 (`EDGAR_DELISTING_DENOMINATOR.md`
§7be) and the gate's coverage of dated exits is 25.4% for 1998 and lower before
it, so the companies that failed in those years are largely absent and cannot be
counted. Lengthening the survivors' history there makes the window **more**
survivor-weighted, not less.

**What follows for a study.** A cross-section that reaches before ~2002 is
reading a universe whose failures are missing in a proportion this corpus cannot
measure. That is a different and worse condition than the 52.04% coverage the
gate reports for the denominator as a whole, and it is why the four limitations
recorded with the owner's decision name the oldest years first.

### 0.2 `symbol_aliases.valid_to` is **exclusive**

The last day a security owns a ticker is `valid_to - 1 day`. A `NULL` means the
alias is open-ended — the SEC publishes it as current — and **not** that the end
is unknown.

```sql
-- which security held 'ACME' on 2004-06-30
select security_id from symbol_aliases
where alias_kind = 'ticker' and alias_value = 'ACME'
  and valid_from <= '2004-06-30'
  and (valid_to is null or valid_to > '2004-06-30');
```

Resolution is **per date**, never per ticker. Tickers are reused: two unrelated
companies can hold `ACME` in different decades, and asking "which security is
ACME" has no answer.

### 0.2a The per-date query can return **more than one row**

The query in §0.2 looks like it resolves to one security. It does not always,
and the failure is silent: `fetchone()` returns whichever row the database
produced first.

**Measured 2026-11-19: 1,072 of 17,342 distinct tickers — 6.18%, one in
sixteen — have intervals that overlap another security's.** `DIS` is the worked
example. Two rows cover 2015-11-27:

| security | valid_from | valid_to | issuer | price history |
|---|---|---|---|---|
| 14164 | 1990-01-01 | *(open)* | WALT DISNEY CO | 2018-06-25 .. 2026-09-04 |
| 4232 | 1995-11-13 | 2019-10-07 | WALT DISNEY CO/ | 1995-11-13 .. 2019-10-04 |

The intervals disagree with the prices: the row claiming the ticker from 1990
has no print before 2018. So **picking either is inventing an identity**, and
the honest result is `UNRESOLVED`.

Taking the *earliest* interval — which looks deterministic and therefore safe —
is how `tradeit.decide.runner` resolved `DIS` to security 14164 over a
2003-2009 window, where it printed on **0 of 1,763 sessions**. That cost more
than a missing name: the backtest engine skips an entire session when any held
instrument lacks a print, so one bad identity can suppress every decision in a
run while the run still completes and reports a result.

```sql
-- correct: ask, and be prepared for 0, 1 or 2+
select security_id from symbol_aliases
where alias_kind = 'ticker' and alias_value = :ticker
  and valid_from <= :as_of and (valid_to is null or valid_to > :as_of);
```

Count the rows. One is an answer; zero and two are both `UNRESOLVED`, and they
have different reasons worth reporting separately — *"no security held this
ticker then"* against *"two securities claim it"*.

### 0.2b A security's ticker intervals are **intersected**, so it cannot hold two tickers in turn

`tradeit.research01.series.adjudicated_window` reads every `ticker` interval of
one security as an **independent claim about one symbol** and keeps the
narrowest reading: the latest `valid_from` and the earliest `valid_to`. The
backtest corpus loader admits only the bars inside that window.

That is right for what the corpus holds — measured 2026-12-06, **no security
carries two different ticker values** — and wrong for a rename. Writing
`MGPI [1990, 2026-11-02)` and `CASK [2026-11-02, open)` against security 2955
gave it the window `[2026-11-02, 2026-11-02)`: **every bar excluded, no
history at all**, with no error. A closed interval is also what the exit
readers take for the end of a security's life, so the same edit reads as a
delisting that never happened. It was written and reverted within the hour.

**The read rule.** Do not record a mid-life ticker change in `symbol_aliases`.
A rename after the corpus ends goes in `docs/research/ticker_changes.json`, which
`tradeit.forward.renames` checks against the corpus and hands to the forward
resolvers. Teaching the corpus to model a rename is a change to the
survivorship readers and needs its own case.

### 0.3 Rows the corpus knows are wrong are **still in the tables**

This corpus bounds what it *reads* rather than destroying what it was *sent*, so
an audit can always see the vendor's error:

* **~3,900 bars fall on days the US market was closed** — July 4th,
  Thanksgiving, Good Friday, and 2025-01-09, the national day of mourning. The
  importer now refuses new ones; these arrived before it learned to.
* **~91,000 bars sit outside their security's adjudicated interval** — the
  splice-detection work placed them there rather than deleting them.

Both are excluded by `tradeit.research01.series.price_series`, which is the
supported read path. **A raw `SELECT` includes them.**

### 0.4 Names are **point-in-time**

`issuers.display_name` is the registrant's name as its most recent index row
rendered it. Yahoo! is `YAHOO INC`, not Altaba. BlackBerry is
`RESEARCH IN MOTION LTD`. Block is `SQUARE, INC.`

**A name search for a renamed company returns nothing and looks like absence.**
Five major companies were reported missing from this corpus on exactly that
mistake; all five were present. **Search by CIK.**

**Added 2026-12-22:** `issuer_name_spells` (below) holds every name each issuer
filed under, with dates, read from the EDGAR full-index. The dashboard shows a
stock that still trades under its newest name and one that stopped under the
name it had *before its last day*, and its search matches every spell — so a
search there for "Meta" or "Facebook" both find META. **A query on
`display_name` is still point-in-time**; the rule above still holds for it.

### 0.5 `class_label` was not always a class label — **fixed, not documented**

This entry is kept as a record of a trap that no longer exists, because notes
written before 2026-09-08 still describe it.

The column once held two unrelated things: a real share-class title taken
verbatim from a Section 12(b) cover table (`Class A Common Stock, $0.001 par
value`) for 879 rows, **and** paragraphs of identity reasoning — up to 4,156
characters — for the 34 curated control securities. A reader had to check
`source` before believing the column.

`scripts/research01_cleanup.py` moved the prose to `securities.identity_evidence`
(migration `0017`) and left `class_label` NULL on those rows, which is the
honest value: a share-class title was never established for them. Nothing was
discarded, and the move was verified byte-for-byte against an independent
extract. **Measured after the move: `class_label` is at most 128 characters
across all 879 rows that have one.**

```sql
-- a share-class title, for every row that has one
select class_label from securities where class_label is not null;
-- why an identity is believed, for the 34 control securities
select identity_evidence from securities where identity_evidence is not null;
```

### 0.6 A "failure" in a splice-preventing fetch is not a coverage gap

The price backfill asks the vendor only for each registrant's **own** lifetime.
When a different company later took that ticker, the request returns nothing and
is logged as a failure. Measured: of 678 such failures the vendor could serve,
**547 (81%) were a different company's series.** The failure count is the number
of times the system refused to guess — reading it as missing data inverts its
meaning.

---

### 0.7 A bar can have a price and **no trade behind it**

The vendor keeps emitting rows after a security stops trading. §0.3 records the
zero-price version of this; the same rows also appear with a *non*-zero price
that is pure placeholder. Security 4565 is the worked example:

```
2005-11-09   o/h/l/c  0.0001   volume 0
2005-11-10   o/h/l/c  92000    volume 0
2005-11-11   o/h/l/c  0.0001   volume 0
```

**What it cost before it was handled:** a pattern study computing forward
returns across these bars reported a mean of **+8,511,217%**. The medians looked
entirely normal, which is precisely why the means were believed for as long as
they were.

**Now handled by `price_series`, `CorpusSessionData` and both price views
alike**, through one rule, `tradeit.research01.series.admit_prints`:

> A bar with volume is a print. A bar with **no** volume is served only as an
> exact flat copy (`open = high = low = close`) of the last close that actually
> traded, and never across a split ex-date.

**Why not simply refuse every zero-volume bar.** That was the obvious rule, and
it was measured and rejected:

| zero-volume raw bars, positive price | count | share |
|---|---|---|
| flat copy of the previous close — a quiet day on a thin stock | 1,935,200 | 86.5% |
| has an intraday range nobody traded | 185,879 | 8.3% |
| flat, at a *new* price | 109,063 | 4.9% |
| jumps more than threefold from the previous bar | 11,674 | 0.5% |
| spike-and-back, the 4565 shape | 3,792 | 0.2% |

And of **640,333 runs** of consecutive zero-volume bars, **637,214 are followed
by trading again** — 23,136 of them after more than ten sessions. Only 2,101 runs
(71,185 bars) end a series. The backtester retires a holding after ten sessions
of *silence*, so refusing every zero-volume bar would have delisted 23,136 live,
quiet stocks — pessimism of exactly the kind this corpus's survivorship work
exists to measure rather than invent.

**Measured effect of the rule** over every raw bar: **560,100 refused (1.581%)
across 3,353 securities**; 1,677,687 carried closes served. By decade: 1990s
41,704 · 2000s 234,029 · 2010s 235,462 · 2020s 48,905.

**For 26 securities the rule removes the entire series, measured 2026-11-17.**
They hold price rows and **no row has volume**, so both views return nothing
and `select * from v_prices_raw where security_id = …` is empty for a security
the table plainly has rows for. Two different things sit in that bucket and
only one is junk:

| | |
|---|---|
| ASKE (Alaska Pacific Energy) | all 329 rows are `999999.9999` at zero volume — a vendor sentinel stored as a price. Nothing is lost |
| CFCI (CFC International) | 2,537 rows, **64 distinct closes from $0.06 to $19.02** — a real price history whose volume was never recorded |

The rule is right either way: a bar nobody traded is not a price you could
have transacted at, and §0.7 above records why refusing them wholesale was
measured and rejected for the ordinary case. But **"the view returns nothing"
and "the corpus holds nothing" are different facts**, and for these 26 only
the first is true.

`security_summary` therefore carries **two counts**: `price_rows` is what the
table holds and `priced_rows` is how many of those actually traded. A security
whose two counts disagree is holding rows that are not prices, and the
listing filters on the second. Found by sorting the securities list by price
and seeing one at exactly $1,000,000.

**Two things it does not do.**

* **A served carry is still a day nobody traded.** It keeps a quiet stock
  present with an unchanged mark; it is not a price you could have transacted
  at. Anything that transacts at a bar — a fill, the endpoint of a forward return
  — must still require `volume > 0`. The fill model already does;
  `scripts/pattern_tradability_filter.py` shows it for a study.
* **A raw `SELECT` sees every one of them.** Bounded on read, not deleted, like
  every other entry in this section.

## 1. The identity spine

Nine concepts are kept apart deliberately: issuer identity, security identity,
ticker identity, listing venue, filing venue, legal lifecycle, security
lifecycle, mapping quality and adjudication completeness. Most of the schema's
complexity is the cost of not collapsing them.

```
issuers ──< issuer_identifiers        (CIK, and other registry keys)
   │
   └──────< securities ──< symbol_aliases         (tickers, per-date validity)
                  │
                  ├──< security_price_facts
                  ├──< security_corporate_action_facts
                  └──< security_fundamental_facts
```

### `issuers` — 40,819 rows

| column | meaning |
|---|---|
| `issuer_id` | primary key |
| `display_name` | **point-in-time** name — see §0.4 |
| `note` | which cohort seeded it, e.g. `index-cohort/1994` |
| `source` | `edgar_full_index`, `sec_fsds_sub`, `edgar_filing_text`, `control_identity_evidence` |

### `issuer_identifiers` — 40,820 rows

The registry keys. `namespace = 'sec_cik'` is the SEC's own key for a
registrant; `value_normalized` is what to join on. `citation` states, in prose,
what evidence established the identifier — **every row carries one**.

The design is deliberately regulator-neutral: an issuer with no SEC CIK (a bank
filing with the FDIC) is keyed on `fdic_cert` instead. Do not assume `sec_cik`
exists for every issuer.

### `securities` — 41,698 rows

One row per tradeable security. **An issuer may have several**: 879 share-class
securities were created from Section 12(b) cover tables, so Alphabet has one row
for `GOOGL` (Class A) and one for `GOOG` (Class C).

**The placeholder is not orphaned.** Each issuer also keeps its original
`class_label IS NULL` security, which carries the **fundamentals** — those are
issuer-level financials belonging to no single class. **Joining a class's prices
to its issuer's fundamentals goes through `issuer_id`, not `security_id`.**

### `symbol_aliases` — 18,913 rows

| column | meaning |
|---|---|
| `alias_kind` | `ticker` is the evidenced kind; `vendor_symbol` is weaker and must be asked for explicitly |
| `alias_value` | stored in the rendering that can be **priced** — `BRK-A`, not the filing's `BRK.A` |
| `valid_from` / `valid_to` | **half-open** `[from, to)` — see §0.2 |
| `knowledge_time` | when this belief was formed; later beliefs supersede earlier ones |
| `citation` | the filing sentence that binds the symbol, verbatim |

`knowledge_source` values and what they mean:

| value | strength |
|---|---|
| `edgar_filing_text` | the registrant's own words, with the sentence quoted in `citation` |
| `sec_company_tickers` | SEC's published current CIK→ticker file |
| `eodhd_symbol_span` | vendor-derived; weakest, 4 rows |
| `control_identity_evidence` | human-verified control |

---

## 2. The fact tables

### `security_price_facts` — 71,197,370 rows

Two rows per session per security — see §0.1. `volume_adjusted` says whether the
volume was scaled by the same factor as the prices.

Four check constraints hold on every row and are worth relying on:
`high >= low`, `high >= open`, `high >= close`, `low <= open`, `low <= close`,
`volume >= 0`. Measured: **0 violations in 65.7 million rows.**

### `security_corporate_action_facts` — 218,666 rows

`action_type` ∈ {`split`, `cash_dividend`, `stock_dividend`, …}. For a split,
`ratio` is the multiplier — `4` for a 4-for-1, `0.1` for a 1-for-10 reverse.
**`ex_date` is the ex-date, not the announcement date.**

A split applies to a bar only when its ex-date is **strictly after** the bar: a
split on the bar's own date is already in that day's print.

Verified against known history: AAPL 4:1 (2020-08-31) and 7:1 (2014-06-09),
TSLA 5:1 and 3:1, NVDA 10:1 and 4:1, AMZN 20:1 — all present at the right date
and ratio.

### `security_fundamental_facts` — 92,022,159 rows

From the SEC Financial Statement Data Sets. **Effectively begins 2011Q3**, not
2009 — the earlier archives are 223-byte headers.

`knowledge_time` is when the filing was public; `period_end` is what the number
describes. **Reading by `period_end` is look-ahead.** Always filter
`knowledge_time <= as_of`.

`basis` distinguishes as-reported from restated values.

### `filings` — 3,528,865 rows

One row per filing from the EDGAR full index. **Incomplete for issuers seeded
from `sec_fsds_sub`**: the index seeder skipped issuers already held, so 7,169
of 7,255 XBRL-cohort issuers show a last filing earlier than their own exit
date. Restrict to `issuers.source = 'edgar_full_index'` for any analysis that
depends on filing history being complete.

---

## 3. Tables declared and empty

53 tables exist for later phases and hold **0 rows**: `ohlcv_bars`,
`instruments`, `listings`, `patterns`, `backtest_runs`, `portfolios`, `orders`,
`trades` and others. **`ohlcv_bars` being empty is the one that surprises
people** — all prices live in `security_price_facts`; `ohlcv_bars` belongs to
the separate `full-01` machinery.

---

## 3a. The views — the short answer to everything in §0

Built by `scripts/research01_build_views.py`, defined in
`tradeit.research01.views`, rebuildable at any time. **They add no rows and
alter none**; dropping one costs nothing.

| view | what it gives you |
|---|---|
| `v_prices` | one row per session, **adjusted**, holiday and spliced bars already excluded, latest revision only |
| `v_prices_raw` | the same, on the **unadjusted** print |
| `v_security_tickers` | one row per ticker held, with `last_day` **inclusive** — the off-by-one in §0.2 already done |
| `v_registrants` | every registrant with a CIK, with `has_ticker` / `has_prices` coverage flags |

```sql
select * from v_prices where security_id = 42 order by session_date;
```

That query is correct by construction. It reads a full 9,237-bar series in
**0.09s**, and `tests/unit/test_research01_views.py` asserts the view returns
**identical** sessions to `price_series` — the views are not a second opinion.

`trading_sessions` is a materialised table, not a view, because an exchange
calendar cannot be expressed in SQL. Rebuild it whenever the corpus is extended.

### Fundamentals: a backfill with holes, and two ways to misread it

`security_fundamental_facts` holds 92,022,159 rows and both of these will bite.

**It is not point-in-time before roughly 2013.** `knowledge_time` begins in
**2009** and the median gap from `period_end` to `knowledge_time` is **1,574
days**, with 97.6% exceeding 400. SEC's XBRL datasets start around 2009 and
restate history, so the recorded instant is when this corpus learned a fact,
not when the market could have. Securities with an annual figure both knowable
at the session and fresh (period end within two years):

| session | securities |
|---|---|
| 2005-06-30 | **0** |
| 2010-06-30 | 409 |
| 2013-06-30 | 7,584 |

**A study that ignores `knowledge_time` reads a 2016 restatement into a 2013
decision**, and one that respects it finds nothing at all before 2013.

**2,664,473 rows (2.895%) have a NULL `value`.** They cluster in concepts a
filing tags whether or not there is an amount:

```
446,687  CommitmentsAndContingencies
156,082  PreferredStockValue
 79,879  IncomeTaxExpenseBenefit
 42,707  Revenues
```

**NULL is not zero.** Reading one as zero puts a company with unknown equity at
the bottom of every quality ranking, and `float(None)` will simply kill a long
job — it ended a 32-minute run that a 30-security staging pass had not
contained a single NULL to reveal.

### `filings` holds company-filed forms only, and that is deliberate

**8,260,531 filings**, up from 3,528,865 on 2026-09-10. The addition came
entirely from the EDGAR full-index already on disk — 129 quarters, 1994 to
2026, 27,084,670 rows — of which the corpus had ingested 11.4%.

Two rules decide what is in this table, and both change what a query means.

**Ownership forms are excluded.** EDGAR lists a filing once *per filer*, and an
ownership form has two: the reporting owner and the subject company. A Form 4
filed by Bank of Nova Scotia about Foamex International appears in the index
under **both** CIKs, and `filings` has `UNIQUE (accession)` — one row, one
issuer. The corpus resolves such filings to the **subject**, because "filings
about company X" is what a research query means. The index cannot say which of
the two CIKs is the subject, so Forms 3/4/5, SC 13*, SC 14*, 13F and 144 are
**not ingested from the index at all**. Those already present came from other
sources and are attributed to the subject.

**So do not count Form 4s here and conclude anything about insider activity.**
The 396,721 Form 4 rows are whatever earlier work loaded, not a census.

**Ambiguous attributions are skipped, not guessed.** Even among company-filed
forms, 471,673 accessions appeared under more than one tracked CIK and were
left out. A wrong issuer is read as evidence; a missing filing is read as
absence, and absence is the safer error.

**Filings exist for 40,818 tracked CIKs only.** 12,518,837 index rows belong to
filers this corpus does not track and were skipped. This is not an EDGAR
mirror.

### Sectors: `issuer_sic_observations`, and why the earliest filing is the wrong one

**12,871 issuers carry a SIC classification**, covering **13,327 of 14,257
priced securities (93.5%)**. It is the only sector classification in this
corpus, it came from SEC filing headers rather than a vendor, and it is
point-in-time.

```sql
-- the classification in force for an issuer on a given date
select sic_code, division, observed_on, accession
from issuer_sic_observations
where issuer_id = ? and observed_on <= ?
order by observed_on desc, knowledge_time desc limit 1;
```

**Observations, not labels.** Each row is one filing's statement of the code,
carrying the filing date and the accession that said it. A company's SIC
changes, so "what sector is this?" and "what sector was this in 2008?" are
different questions and only the second matters to a backtest.

**Descriptions are usually empty, and that is correct.** The `.hdr.sgml` header
states `<ASSIGNED-SIC>3571` and nothing more. The older tab-delimited headers
carry the SEC's wording; the modern SGML ones do not. Filling the gap from a
lookup table of our own would be a different claim wearing the same field.

**A registration statement predates classification.** The first fetch took each
issuer's *earliest* filing, on the reasoning that it gives the longest span
over which the observation is the best available answer. For 1,283 issuers it
returned nothing at all — and the cause was not throttling or bad parsing but
the SEC: the earliest filing is an **S-1, SB-2, 10SB12G or REGDEX**, filed
before a SIC code had been assigned. Re-fetching those issuers' *latest*
filings recovered 1,214 of the 1,283.

So: **the earliest filing is the wrong place to ask, for any issuer whose
earliest filing is a registration statement.** If you extend this table, fetch a
periodic report.

**69 issuers have no SIC in any filing checked.** That is a real absence, not a
gap in the fetch, and it should be read as `UNRESOLVED` rather than filled.

### `security_industry_summary`: each priced stock's figures, prepared for the industry comparison

A derived table, like `security_summary`, written by `tradeit corpus
build-industry` (`src/tradeit/research01/industry.py`) and read by the stock
page's Industry tab. One row per common stock that printed on the comparison
date, with its SIC code as of that date and seven figures: price change over 3
and 12 months (split-adjusted, no dividends), revenue growth between the two
latest fiscal years, free cash flow yield on enterprise value, price to
earnings, price to book and market value. **A null is a figure the filings
could not support**, never a zero: negative earnings leave price to earnings
null, and an unstated debt balance leaves the yield null.

**The comparison date is the day most series end, not the latest.** On
2026-12-21, 5,749 series ended on 2026-09-04 and two ran on to 2026-09-14 with
stray bars. `max(last_session)` picked the later date and compared those two
with nobody; the build takes the most common last session instead.

**Industry names are not in this corpus and must not be put in
`sic_description`.** That field is what a filing said, and 0 of 437 codes carry
one. The names shown are the SEC's published code list, held in
`src/tradeit/edgar/sic_titles.py`; one code in the corpus, 1044, is not on it
and is shown as a number.

### `issuer_name_spells`: every name an issuer filed under, with its dates

A derived table written by `tradeit corpus build-names`
(`src/tradeit/research01/names.py`) from every quarter of the EDGAR full-index on
disk. One row per **spell** — an unbroken run of one name — per issuer with a
CIK: the name **verbatim** as the index rendered it, the first and last date it
was filed under, and how many index rows carried it. A company that went A, B,
then back to A has three spells. Measured 2026-12-22: all 40,818 issuers with a
CIK were found in the index, and 4,560 file today under a name different from
`display_name` (1,746 of the stocks that still trade).

**Which name to show depends on whether the security still trades.** Today's
name for one that does; for one that stopped, the spell in force *strictly
before* its last day. The newest name for everyone was tried first and was
wrong for exactly the securities this corpus exists to keep: after a takeover
or bankruptcy the registrant often lives on as a shell, so Hornbeck Offshore's
newest name is `Hercules Sub LLC`, Time Warner's `WARNER MEDIA, LLC` and the old
General Motors' `Motors Liquidation Co`. *Strictly* before, because a merger
that closes on the delisting day renames the registrant that same day. And
"last day" is the **earlier** of the ticker interval's end and the last priced
session: Time Warner's interval runs to 2018-07-05, its last price is
2018-06-15, and the registrant became `WARNER MEDIA, LLC` in between.

**Index names can alternate around a rename.** Yahoo's rows switch between
`YAHOO INC` and `ALTABA INC.` seven times between 2016-10 and 2017-06, so its
spells alternate too and YHOO, last priced 2017-06-16, shows as Altaba. The
spells are kept as the index wrote them rather than smoothed: smoothing would
need a rule for which rendering is "real", and that is inventing a fact.

**`display_name` is not changed and must not be.** It is the name identity was
decided under, and §0.4 describes it. A name in either place is a label, never
an identifier.

### `issuer_report_domicile`: where each company is incorporated, report by report

A derived table written by `tradeit corpus build-domicile`
(`src/tradeit/research01/domicile.py`) from `sub.txt` in every quarterly SEC
financial statement data set ZIP on disk. One row per annual or quarterly
report (10-K, 10-Q, 20-F, 40-F and their amendments) of an issuer with a CIK:
the form, the filing date, and `countryinc` and `stprinc` **verbatim**.
Measured 2026-12-22: 412,518 reports for 16,887 issuers from 70 archives
(2009Q1's archive holds no filings).

**Read it before dividing a price by a share count.**
`CommonStockSharesOutstanding` counts the issuer's *own* ordinary shares. A
company incorporated abroad often trades in the US as American depositary
shares, each standing for several of them, and **no table here records the
ratio** — it is printed on the annual report's cover, which the data sets do
not carry, and `dei:EntityPublicFloat` is absent too. Measured on the industry
table: Akari Therapeutics' market value came out at $1.05 trillion (2,000
ordinary shares to a depositary share) and PDD's about four times too large,
which looks plausible and is worse. Arm's, at one to one, was right — so the
form cannot tell them apart.

**The read rule** (`doubt_for`): a share count is used on a day only when the
latest periodic report filed *strictly before* it is domestic (10-K or 10-Q),
**and** the most recent report that states incorporation says the United
States. Everything else is withheld, with the reason in words. Three traps
found building it:

- **A 10-K is not proof.** Akari and Zai Lab file 10-Ks as foreign companies
  that kept their depositary shares.
- **Country codes collide with state codes.** `KY` is the Cayman Islands and
  Kentucky, `CA` Canada and California, `DE` Germany and Delaware. `countryinc`
  must be compared with countries only; read as a state it made Zai Lab
  American.
- **About one report in ten leaves incorporation blank** (2026Q2). A blank is
  not domestic: the latest earlier report that states it is used, and an
  issuer none of whose reports states it is withheld. That catches Eaton and
  Medtronic, and also withholds Palantir and HCA, which are domestic — the data
  sets cannot tell those apart, and guessing from the business address was
  rejected because Royal Caribbean is in Miami and incorporated in Liberia.

Measured on the 5,749 stocks of the 2026-09-04 industry table: 4,093 used,
798 withheld for a 20-F, 124 for a 40-F, 224 because no report states
incorporation, and the rest for a stated foreign incorporation — 1,656 in all.

**Added the same day: the cover page settles most of them** (next section).
With it, 1,171 of the 1,656 are used — 141 as depositary shares at the ratio
the cover states, the rest as the company's own shares — and 485 stay
withheld: blank-check companies whose symbol is a unit, warrant or right
rather than a share, covers that do not list the symbol, ratios not stated
plainly, and companies with no readable cover.

### `issuer_annual_cover`: what each annual report's cover says trades

A derived table written by `tradeit corpus build-domicile` from the pages
`tradeit corpus fetch-covers` keeps under
`/Users/ericsasson/Documents/TradeItData/edgar/covers/<cik>/`
(`src/tradeit/research01/covers.py`). One row per registered class on the
cover of each company's latest 10-K, 20-F or 40-F: the title and trading
symbol **verbatim**, the incorporation code, and the report's form, filing
date and URL. A cover that could not be read is one row with no class and a
`status` saying why. Fetched 2026-12-22 for the 1,464 companies then
withheld: 1,453 had an annual report in the local index, 1,442 pages were
served, 1,333 read as covers listing 2,007 classes, 110 list no class on an
exchange (15(d) reporters) and 10 were not served.

The page read is `R1.htm`, the rendering the SEC builds from the filing's
inline XBRL (about 80 KB; the report itself runs to megabytes and sec.gov
ignores `Range`). **Read by a program, not by a person**: nothing here is
`MANUAL_VERIFIED`. The reader refuses rather than guesses:

- **A depositary class under the security's symbol sets the ratio, whatever
  else the cover lists there.** Akari lists its ordinary shares under AKTX as
  well, registered only to support the depositary shares.
- **"Depository" counts**, misspelt, as on Akari's cover; and the test runs on
  letters alone, because markup glues words ("Americandepositary",
  "representedby").
- **A ratio is read only per one receipt** — "each …" or "one … share
  representing". Not from "per share": every title's par value says that, and
  PDD passed on it alone before this was narrowed. "Ten ADSs representing one
  share" is refused rather than read as one.
- **A symbol given before the cover's only class is paired with it** (Check
  Point, Infosys, HCA list the symbol first); with two classes it is not.
- **A title is judged by how it begins**: "Units, each consisting of one
  ordinary share" is a unit; "Class A ordinary shares included as part of the
  units" is a share.
- **A cover filed on or after the day is not read for it.** The covers fetched
  are those filed before 2026-09-04, the industry table's date.


### Some bars are priced at zero, and they are not prices

**11,580 raw bars across 248 securities have an open, high, low and close of
exactly 0.000000.** They cluster at the *end* of a security's series — the
vendor emitting placeholder rows after a stock stops trading — and at least one
carries a non-zero volume (110 shares at a price of zero, which nobody traded).

They are 0.0327% of raw bars and heavily skewed late: **324 before 2010, and
over 11,000 after**, with the largest counts in 2017–2020 and 2023–2025.

```sql
select count(*) from security_price_facts
where adjustment_basis = 'raw' and (open<=0 or high<=0 or low<=0 or close<=0);
```

**Why it matters more than the count suggests.** Treating one as a real print
books a **−100% return** on a session nobody traded, and because they sit at
the end of a series they land exactly where a survivorship study is most
sensitive. `OhlcvBar` rejects them — prices must be positive — which is how
they were found, but `price_series` returns a plain dataclass and will hand
them to you unvalidated. `CorpusSessionData` excludes and counts them
separately from its other exclusions.

### A view that was named wrong, and what it means

`v_registrants` was called **`v_dead_registrants`**, and its comment said it
returned *"every registrant EDGAR shows exiting"*. It never filtered to exits.
Measured: **40,818 rows — every issuer carrying a CIK**, which is the whole
table. Anyone who trusted the name would have taken a *coverage* denominator
for a *survivorship* one, and reported a much healthier survivorship picture
than the corpus supports.

`issuers` has no lifecycle column at all — only `issuer_id`, `display_name`,
`note`, `ingested_at` and `source`, and `source` records how a registrant was
*seeded* (`edgar_full_index`, `sec_fsds_sub`), not whether it died. The exit
population is derived from filing evidence and belongs with the denominator
work, not with a view over `issuers`.

**If you want the companies that stopped trading, ask the prices, not the
registrants.** A security whose raw series ends before your window does is a
measured fact and needs no inference:

```sql
select security_id, min(session_date) first, max(session_date) last, count(*) bars
from security_price_facts where adjustment_basis = 'raw' group by security_id;
```

That scan takes a few minutes and is worth caching. Of 14,257 priced
securities, **4,306 were tradeable in January 2000 with at least 250 bars, and
1,737 of those — 40.3% — stopped printing before 2010.**

### `corpus_readme` — the guide book, inside the file

A view fixes the traps expressible as SQL. The rest — that names are
point-in-time, that a fetch "failure" often means the system refused to guess,
that **no result computed here is evidence of profitability** — can only be
*stated*, and a statement in a markdown file beside the database helps nobody
who was handed only the database.

```sql
select topic, applies_to, guidance from corpus_readme order by ordinal;
```

Ten entries, **ordered by how badly the mistake hurts** rather than
alphabetically, so a reader who takes only the first row has taken the one that
matters. It is generated from the same constants in `tradeit.research01.views`
that build the views, dropped and rebuilt on every run, and
`tests/unit/test_research01_readme.py` asserts that every view the module
creates is mentioned in it and that every `applies_to` names an object that
actually exists — a guide pointing at a table that is not there is worse than
no guide.

Rebuild both halves with `scripts/research01_cleanup.py`, or
`prepare_corpus(session)` in code.

### Reading the corpus for a backtest

`tradeit.backtesting.corpus.CorpusSessionData` is the supported path, and three
of its choices are reading rules in their own right.

**Use `raw`, not `total`.** Today's split-adjusted history for a stock that
split last year is not history anybody could have traded: the adjustment factor
comes from a split that had not happened, so every earlier bar carries future
information. A backtester trades the print and changes the share count when a
split arrives — `security_corporate_action_facts` is what tells it to.

**The price index cannot serve a cross-section.** `ix_security_price_pit` leads
with `security_id`, so "one session, every security" — exactly what a
backtester wants — reports `SCAN` over 71 million rows. Declare a universe and
read it per security instead: **62,900 bars for 50 securities over five years
in 0.52 seconds**, measured. This is the same shape as the fundamentals problem
migration `0016` fixed, and it has not been fixed here because a declared
universe is the right way to specify a backtest anyway.

**`knowledge_time` currently equals the session close on every raw bar.**
Measured across 116,262 raw bars in a fourteen-security sample: all of them,
with none learned late. A point-in-time bound therefore drops nothing today. It
still belongs in any backtest read, because the corpus is growing and a
correction backfilled to a 2015 bar must not become tradeable in 2015 the
moment it lands. Note that the 327,924 multi-revision keys mentioned above did
not fall in that sample — do not conclude from it that the corpus has no
revisions.

### The one thing the views cannot do

**A view takes no `as_of`, so it cannot be point-in-time.** `v_prices` returns
*the current belief*. 327,924 keys in this corpus carry more than one revision,
so this is a real difference and not a technicality.

**Anything asking what was knowable on a past date must use
`price_series(session, security_id, as_of=...)`.** The views serve the simple
case; they do not replace the library, and this warning is repeated inside each
view's own SQL where `.schema` will show it.

## 4. How to read it correctly

**Use the library.** `tradeit.research01.series.price_series` applies the
adjudicated interval, the exchange calendar, per-date alias resolution and
point-in-time revision selection. A raw `SELECT` gets none of that.

```python
from tradeit.research01.series import price_series
bars = price_series(session, security_id, as_of=datetime(2026, 1, 1, tzinfo=UTC))
```

If you must query directly:

1. filter `adjustment_basis`
2. filter `knowledge_time <= as_of`
3. resolve the alias **per bar date**
4. exclude non-session dates (`tradeit.core.calendar.TradingCalendar`)
5. apply `tradeit.research01.tradability` before assuming a day was tradeable
6. before dividing a price by a share count, apply
   `tradeit.research01.domicile.basis_for` — a foreign company's count is of
   its own shares, not the depositary receipts that trade (see
   `issuer_report_domicile` and `issuer_annual_cover`)
7. read only `unit in ('USD', 'shares')` for anything divided into a dollar
   price. A company reporting in another currency files a figure in it and,
   for some years, in dollars too, and the first-filed value can be either:
   PDD's equity is in dollars for 2022 and 2023 and in yuan from 2024, so its
   latest value reads seven times its predecessor
8. a share count describes its `period_end`; a split recorded after that and
   by the price's day leaves it counting shares that no longer exist (HDFC
   Bank's 2025 two-for-one halved its market value). The figures withhold it
   rather than scale it, because a filing made after a split often restates
   the count already. Measured 2026-12-22: 145 of the industry table's stocks
   with a market value had one

---

## 5. What this corpus does **not** claim

* **It is not survivorship-safe.** The gate returns `PARTIALLY_SURVIVORSHIP_CORRECTED` as of 2026-09-12 — 8,079 of 21,618 dated Exchange Act exits priced, 37.4% — which is a measurement and not a permission; the standing rule against believing its numbers did not lift with it (§7e). Of 30,646
  registrants with a confirmed dated EDGAR exit, identity is held for 100%, a
  ticker for ~32%, and prices for ~21%. **No strategy result computed on it
  today is evidence of profitability.**
* **Completeness is measured; correctness beyond that is not.** 91.3% of dead
  registrants' series reach within three months of the exit. A dense series
  reaching its exit can still be another company's data spliced in.
* **It is a *daily* corpus.** No intraday data exists.
* **Pre-2006 exchange-delisting evidence does not exist in EDGAR.** For
  1994–2001 the exits are Form 15 *reporting* exits, not delistings.

---

## 6. Maintaining this document

**A new fact about how to read the corpus belongs here on the day it is found.**
The six traps in §0 were each discovered by getting an answer wrong first. When
the next one appears — and the rate of discovery says it will — add it to §0
with the wrong answer it produced, because the wrong answer is what makes the
rule memorable.

### 0.8 A bar can have volume, clear a liquidity floor, and still be a bad print

§0.7 records the placeholder bar with **no** volume. This is the harder case:
bars that carry volume, pass every guard built so far, and are still arithmetic
nonsense. Security 79 is the worked example:

```
2001-03-13   close    39.50
2001-03-14   close 2,420.00
2001-03-15   close    40.00
```

A sixty-fold round trip in two sessions, **119 times** in its decade, with no
corporate action recorded on any of those dates. Later stretches hold 3,620 with
real volume days after a 1.05 print.

**Both existing guards pass it, and one is actively defeated by it:**

| guard | why it fails here |
|---|---|
| the zero-volume rule (§0.7) | these bars carry volume |
| both endpoints must have traded | both endpoints have volume |
| a $1,000,000/day turnover floor | **the defect creates the turnover** — a 3,620 print times any volume clears a million dollars by itself |

**The read rule that does catch it**, used by the indicator screen and available
to anything else that needs it:

> Refuse a session whose 14-period ATR exceeds the share price itself
> (`atr_percent > 1.0`). An average true range larger than the whole price is
> not a volatile security; it is a series whose adjacent bars differ by more
> than the entire price with no corporate action to explain it.

It is computed from the trailing window only, so it is point-in-time and a live
system could apply it on the day.

**Measured on the 2000–2009 screening universe:** 40 of 144,806 sampled sessions
(0.03%) across 12 securities. Rare — and on a sample of 1,137 sessions from 100
securities, six such rows moved the mean 63-session forward return from **+408.6%
to +3.2%**. Rarity is not harmlessness; that is the same lesson §0.7 records.

**What is not yet known.** The corpus-wide prevalence has not been measured —
only its rate inside one study universe — and the cause is not established. It
is not the double-counted split of §0.1a, because these prints round-trip rather
than step. Establishing whether it is a vendor unit error, a splice, or an
unrecorded action is separate work.

> **Note, 2026-12-03 — the ATR guard is a signal-day guard, and a short finds
> its gap.** Trial 146 (`SIGNAL_SCOREBOARD.md` §61) shorted the most volatile
> fifth of its universe and selected **security 8365**, whose 2010–2011 series
> interleaves two levels exactly 100× apart (about $1,500 on heavy volume, $15–50
> on a few hundred shares) — the scale of the 1-for-100 reverse split recorded on
> 2014-12-31. On the signal day, 2010-10-04, it printed the high level and
> `atr_percent_14` read **0.455**, inside the 1.0 limit; the fill at the next open
> landed on the $15 print, and the trade lost 13,385%. **The rule refuses a
> round-tripping series only on the sessions it is low**, so anything that ranks
> on volatility — and a short side especially, which is paid when a price falls
> and ruined when it returns — will pick these series out. A study that sorts on
> volatility should also apply §0.10's outcome-level refusal (no leg beyond
> 400%) to every trade, not only to forward returns.

### 0.9 Stored `raw` **volume** is usually already split-adjusted — and to *today's* share count

§0.1a found `raw` closes that were not raw. This is the same failure in the other
column, and it is the norm rather than the exception. Security 1, 2010-01-04:

```
stored raw close   214.0096        the true print
stored raw volume  493,729,600     the true print was ~17.6M shares -- this is x28,
                                   the 2014 7:1 split AND the 2020 4:1 split
```

Across the 2014-06-09 7:1 ex-date the stored close falls 645.57 → 93.70 while the
stored volume runs 349.9M → 301.7M — **continuous**. Genuinely raw volume would
step up sevenfold with the share count.

**Measured across every recorded split** with 10+ single-source bars each side,
by whether volume steps with the split (raw) or runs through it (adjusted):

| bars from | volume adjusted | volume raw | ambiguous |
|---|---|---|---|
| EODHD | **4,706 (82%)** | 797 (14%) | 261 |
| Sharadar (three feeds, raw reconstructed) | 257 (26%) | 510 (60%) | 95 |

**Not uniform within a vendor**, so no per-vendor rule is safe. The Sharadar
"adjusted" share is probably mostly noise — trading activity itself shifts around
a split, and a 2:1 split's expected step is small against it — but that is not
established.

**What it does to a read.** `price_series` multiplies volume by every split it
applies, which is right for raw volume and **double-counts** adjusted volume. So
for an adjusted-volume security, dollar volume comes out inflated by every later
forward split and deflated by every later reverse split — **including splits after
the read's `as_of`**. That is a look-ahead: a 2010 dollar-volume figure knows
what the company did in 2020.

**And it points one way.** On the §26 panel, as an upper bound (treating every
bar as adjusted), for the $1,000,000/day floor:

| floor decision | observations | median 63-session return |
|---|---|---|
| correct | 129,809 | +2.18% |
| **wrongly admitted** — later forward splits inflate | 987 | **+3.34%** |
| **wrongly excluded** — later reverse splits deflate | 8,356 | **−6.25%** |

Up to **7.1%** of floor decisions are wrong, and both errors tilt the floored
sample toward survivors: future winners in, future distressed names out. **Every
result in `SIGNAL_SCOREBOARD.md` that conditions on dollar volume inherits this**
— §27, §28, §32's floor, §33's floor diagnostic.

A window that crosses a split also gets a spurious step in volume for an
adjusted-volume security, which bears on every volume-ratio signal (§24, §25,
relative volume, money flow) — but only in windows that contain an ex-date.

**Status: being fixed as a read rule**, by the same shape as the price fix — the
basis is established per security from its own splits and fails closed where the
evidence is ambiguous.

### 0.10 A price series can step by a factor of thousands with **nothing recording it**

> **The threshold moved on 2026-10-15, by the owner's decision: the factor is
> now 4.0, not 5.0.** It was priced first — 67,377 unexplained steps beyond
> 2.0× across 6,043 securities, costed per candidate factor in
> [`RESEARCH_01_STEP_CENSUS_2026-10-15.md`](RESEARCH_01_STEP_CENSUS_2026-10-15.md).
> Against the twelve securities that have actually damaged a result, 5.0 caught
> **six** and 4.0 catches **nine**, for 3,023 extra flagged sessions and about
> 1,875 lost market moves (5% of upward steps beyond 2.0×).
>
> **Read this before trusting it:** three of those twelve have **no qualifying
> single-session step at all** — 5533 and 3350 move under 2.0× in every session
> and still produced >400% outcomes, because their damage accumulates across a
> holding period. **No single-session threshold can be the primary defence.**
> The outcome-level check that refuses any result containing a leg beyond 400%
> is what caught all twelve, and it is not optional.
>
> Any count below this line that was measured at factor 5.0 is now a lower
> bound. Re-measure before relying on it.

**Found 2026-09-19 by the pattern-event study**, whose mean 21-session return
read **+16.7%** against a median of +0.27%. A mean that far from its median is
not a market, it is a defect, and this is the defect.

The worked example. Security 2114, `YELL`, read through `price_series`:

```
2003-12-17   34.81
2003-12-18   35.97
2003-12-19  275,325.00      x7,653, and it STAYS there
2003-12-22  272,625.00
```

The stored **raw** close carries the step, so this is not the adjustment: it is
what the vendor served. The corpus records exactly two splits for this security,
**1-for-25 in 2010 and 1-for-300 in 2011** — and 25 x 300 = 7,500, the size of
the step. EODHD restated part of this history for splits that had not happened
yet and left the rest alone, which is §0.1a's failure with a different join.

**Measured corpus-wide, through the supported read path** — `price_series`, with
split adjustment applied and every §0.3 exclusion in force:

| | |
|---|---|
| sessions whose close moves beyond 5x with no recorded action | **10,020** |
| securities carrying at least one | **2,268** (13% of 17,433) |
| years affected | **every year, 1990–2026**; 1,000 in 2010, 1,218 in 2015, 586 in 2024 |
| rows pinned at the `999999.9999` column cap, which is this defect hitting a ceiling | 233,472 rows, 247 securities |

The extremes are unambiguous: `0.0001 → 75,630`, `1,905,000 → 499,999,999,950`.

**Why no existing filter catches it.** A price of $275,325 passes a `close >= $5`
floor; an inflated price times a normal share count passes a $1M/day turnover
floor; and §0.8's ATR rule is applied at the *signal* bar, while the step usually
lands inside the *outcome* window, where nothing was looking.

**The read rule.** A return computed across one of these sessions is not a
return. `tradeit.research01.series.unexplained_moves(bars, splits)` returns the
sessions; a study excludes any observation whose outcome window contains one.
The function deliberately does not filter the series itself, because a
5-session outcome and a 252-session one are harmed differently and that choice
belongs to the study, not to the reader.

**What it does and does not change.** Measured against the studies already run:
§42's swing panel has **0.05%** of observations spanning such a session, §41's
twelve-month panel **1.03%**, and the pattern-event scan **0.08%**. Small counts,
but a single +41,479% five-session return — which §42's panel does contain, above
both floors — destroys any arithmetic mean it lands in. Rank statistics are
unharmed; every mean, geometric or arithmetic, must be recomputed with the guard
before it is quoted.
