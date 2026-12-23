# Roadmap — canonical

**This numbering is authoritative.** It was fixed by written authorisation after
Phase 2 and must be used consistently in all documentation, commits, phase
reports and cross-references. It is not to be renumbered again without explicit
authorisation.

**The Status column was measured on 2026-10-23 and had rotted badly.** It said
Phases 8 through 12 were *"Not started"* while Phase 8 and Phase 9 each had a
**closure document**, Phases 11 and 12 each had an **audit**, and Phase 12 had
two ADRs from that same week. The numbering and the scope column are untouched —
only status changed, which is a measurement rather than a redefinition.

**Read a phase document's LAST status section, not its first.** These documents
accrete addenda: Phase 11's audit opens by finding its named components absent
and ends, three addenda later, with the phase closed three days early. On
2026-10-23 the first correction of this column quoted that opening as if it were
the verdict and recorded Phase 11 as part-built, which was wrong in the opposite
direction from the staleness it was fixing. Phase 7 was mis-stated the same way.

That it rotted this far is worth one line, because the cause is structural: a
phase gets audited, the audit document is written, and nothing makes the
roadmap read it. **Status here is a claim about the repository**, so check it
against the repository rather than quoting it: the phase documents and ADRs
cited below are the evidence, and `ls docs/ | grep PHASE_` and `ls docs/adr/`
cannot go stale.

| Phase | Scope | Status |
|---|---|---|
| 1 | Causal / point-in-time data foundation | ✅ Complete |
| 2 | System architecture & data design | ✅ Complete |
| 3 | Market analytics foundation | ✅ Complete |
| 4 | Pattern recognition | ✅ Complete |
| 5 | Breakout detection & confirmation | ✅ Complete |
| — | Empirical data access & validation gate | ✅ Complete (Outcome B) |
| 6 | Fundamentals & earnings quality | In progress. **The denominator has been built and run** — 90,548 registrant timelines, 29,180 confirmed dated exits — and the survivorship gate returned **`SURVIVOR_BIASED`** on every run until 2026-09-12, when the owner adopted §5's denominator and it read **`PARTIALLY_SURVIVORSHIP_CORRECTED`** — 8,371 of 21,618 dated Exchange Act exits priced, 38.7%. On 2026-09-15, after one month of **Sharadar** prices was bought and landed for 1,666 identity-resolved exits, it reads **`MATERIALLY_SURVIVORSHIP_CORRECTED`** — 10,038 priced, 46.4%; a day later, after 1,206 more landed under vendor-derived identity, **11,249 priced, 52.0%**. Both readings are published side by side. **On 2026-09-15 the owner lifted the standing rule with four stated limitations** (`EDGAR_DELISTING_DENOMINATOR.md` §7e): thin pre-2007 coverage, 4.23% of raw prints withheld around contradicted splits, unrecorded splits not caught, and every earlier result to be re-run before it is relied on. **EODHD is subscribed** (personal use, $19.99/month) and supplies most price bars and corporate actions; Sharadar supplies those for the exits EODHD could not price; everything else is free SEC EDGAR. Its fundamentals endpoint returns 403 on this plan, so **the fundamentals spine was built from the SEC Financial Statement Data Sets instead** — imported, indexed for cross-sectional reads, and effectively beginning 2011Q3 rather than 2009 because the earlier archives are headers. Identity is being seeded for the registrants both original cohorts could not see, and their tickers resolved from filing text alone. Splice adjudication places disputed bars outside their security's interval rather than deleting them. **Counts move daily and are deliberately not restated here** — measure them, or read [`RESEARCH_01_DATA_CONTRACT.md`](RESEARCH_01_DATA_CONTRACT.md) |
| — | **Corpus query views** | **✅ Built 2026-09-08.** `v_prices`, `v_prices_raw`, `v_security_tickers`, `v_dead_registrants`: SQL views that encode the read conventions so `select * from v_prices` is correct by construction — one row per session, adjusted, with disputed and non-session bars already excluded. Measured first: the corpus is **not** slow (a full 9,237-bar series reads in 0.02s, 0% free space, indexes correct), so this is an *interface* change, not a performance one, and it adds no rows and alters none. [`RESEARCH_01_DATA_DICTIONARY.md`](RESEARCH_01_DATA_DICTIONARY.md) stays as the explanation of why. Doubles as the dashboard's data layer. **Do this last, before the next milestone starts** |
| — | **Multi-Timeframe & Portfolio Mandate Architecture** | **Specified and now partly enforced.** [`MULTI_TIMEFRAME_MANDATES.md`](MULTI_TIMEFRAME_MANDATES.md) is written; `src/tradeit/portfolio/mandate.py` turns its §4 table into data, refuses timeframes a mandate does not admit, and makes the §4 separation rule executable. **Still owed:** the `bar_status` contract of §5 (deferred deliberately — the system ingests only completed bars, so the column would be constant, and the migration must wait for the write pipeline to be idle), and the regular/extended-hours declaration (§3.3). **The `intraday-01` corpus is deferred and is no longer owed here** — owner decision 2026-10-23, [ADR-0030](adr/0030-day-is-deferred-not-deleted.md): it needs paid intraday data and no further data spend is authorised. The Day mandate is kept and still declines to be scored rather than falling back to Daily bars. Note that this entry's **"must complete before Phase 7"** was already untrue when written against the facts: Phase 7 completed and was audited on 2026-10-17 without `intraday-01`. The clause is left in place, because the gate is not renumbered and the history is not rewritten; the deferral is what resolves it. May overlap Phase 6 |
| — | **Strategy Definition / Builder Architecture** | **Specified and now partly enforced.** [`STRATEGY_BUILDER.md`](STRATEGY_BUILDER.md) is written; `StrategyConfig` was already the versioned, digest-identified definition of §2–§3, and `src/tradeit/strategy/lifecycle.py` adds §5's nine states — promotion one rung with a citation, demotion any distance, an edit dropping to `DRAFT` with no inherited evidence, and `LIVE` refused without the ADR-0004 interlock. `src/tradeit/strategy/validate.py` performs `DRAFT → VALIDATED` against the pattern vocabulary, the detector registry and the mandate, and `src/tradeit/strategy/admissibility.py` applies §5's corpus condition — a version may enter `BACKTESTING` on a survivor-biased corpus and may not climb out of it. **Definitions exist since 2026-11-28** (`src/tradeit/strategy/library.py`): the swing baseline's rule, stop, engine settings and mandate under one digest, which the nightly paper run builds from and the Strategies screen shows -- at `DRAFT`, because no promotion has been recorded, and failing the first gate on a 4-hour timeframe its engine settings enable. **Still owed:** composition from the capability registries (§2) and persistence of versions. **The builder's screens are designed** (2026-12-04, §11 and [ADR-0041](adr/0041-a-builder-run-is-a-registered-trial.md)): a run from the builder is a registered trial counted before it runs. **Slice 1 built 2026-12-04** (define, edit, compare; nothing can run); **slice 2 held by the owner** until new information arrives (§11.4). Follows the multi-timeframe gate; **must complete before Phase 7** |
| 7 | Opportunity scoring | **Built out of order.** The three scores and the portfolio veto exist and are tested (`src/tradeit/opportunity/`), committed before either gate above. **The first half of that debt is paid**: `src/tradeit/opportunity/slate.py` scopes the ranking to one mandate — a slate carries the mandate and timeframe it was drawn from and refuses to be built from a mixture, through the same `UnitOfStudy` the separation rule uses. **Still owed**: it cannot rank strategies that have no definition, which needs the builder's composition and persistence. Recorded here rather than corrected away — the ordering was authorised and was crossed, and pretending otherwise would hide which part rests on nothing. **Audited 2026-10-17** ([`PHASE_07_AUDIT_2026-10-17.md`](PHASE_07_AUDIT_2026-10-17.md)), which found `tradeit.opportunity` **imported by no script at all** — built, tested and standing beside the decision rather than in it. The audit closes *"exercised, and NOT wired"*, naming the wiring as a decision outside its authority; [ADR-0027](adr/0027-score-3-ranks-capital.md) took that decision on 2026-10-18, so **it is now both exercised and wired** |
| 8 | Portfolio construction, risk & compounding | **Audited and closed 2026-10-17** — [`PHASE_08_CLOSURE_2026-10-17.md`](PHASE_08_CLOSURE_2026-10-17.md). `src/tradeit/portfolio/`. The closure records what the work actually was: the machinery had been built and tested and was **almost entirely unexercised**, and three things that had never run had never run for a reason nobody had written down |
| 9 | Portfolio backtesting & Monte Carlo analysis — **includes signal research and indicator ranking** | **COMPLETE 2026-10-17** — [`PHASE_09_CLOSURE_2026-10-17.md`](PHASE_09_CLOSURE_2026-10-17.md), every roadmap requirement built and every module exercised on real data. `src/tradeit/backtesting/` — engine, Monte Carlo, walk-forward, overfitting. Its own summary: *"not three weeks of work — five modules already complete, three built-but-never-run, and one promise the module made and did not keep."* **Market impact was charged for the first time 2026-10-23** ([ADR-0028](adr/0028-market-impact-is-charged.md)), so every result predating that priced orders with no size penalty |
| 10 | Dashboard / research interface — **includes valuation callout, multi-horizon ticker panel, live news & attention, onboard AI assistant** | **In progress — the interface exists and opens on the paper book.** Since 2026-11-28 the home screen is the swing paper book the nightly run records (`--paper`; [`PAPER_FORWARD_2026-11-28.md`](PAPER_FORWARD_2026-11-28.md)), and since 2026-12-13 the two Retirement paper books beside it under their own horizon, never summed ([`prereg/RETIREMENT_PAPER_2026-12-12.md`](prereg/RETIREMENT_PAPER_2026-12-12.md); `--paper` is repeatable): what it holds, what is waiting to fill, what it has traded, its equity, and **what it refused** — each candidate the run turned down, with the stage (ranker, risk, sizing, rounding) and every reason. `tradeit dashboard --record <path>` serves `src/tradeit/api/` and a screen at `/`: recorded runs, one session's decisions with `missing` rendered **above** the results, and the multi-horizon ticker panel with Day and Retirement absent-with-a-reason rather than scored on Daily bars. Constraints in [ADR-0035](adr/0035-the-dashboard-shows-what-the-record-holds.md) — no aggregate across horizons, no control that can trade, identity fails closed on a display field. **Before 2026-11-16 the substrate could not be started at all**: `create_app` requires a record DSN, the runbook's documented command raised `TypeError` for want of a wrapper nobody had written, and `tradeit.api` was imported by its own test and two documents and nothing else. Pointing it at a real record found three defects in the first hour, the largest being that `backtest_runs.trade_count` **was never written** — `NOT NULL DEFAULT 0`, so every run in all three decision records claims zero trades beside 1,402, 106 and 17,392 real trade rows. **The valuation capability is built and the callout is deliberately not** ([ADR-0036](adr/0036-valuation-is-a-panel-not-a-verdict.md)): `src/tradeit/valuation/` computes a free cash flow yield on enterprise value, its rank in the security's own history, the perpetual growth the price implies at several required returns, and a value-trap check, served at `/securities/{id}/valuation` from the **corpus** rather than the record. No verdict is printed --- a multiple has no absolute meaning without growth and risk, valuation is horizon-dependent so one label across three horizons would be the universal Buy/Sell number this architecture forbids, and none of the four fundamental signals measured on this corpus has passed. Debt fails closed: measured over 40 securities, a long-term debt tag resolves for 26, and treating absence as zero would sort the most levered companies as the cheapest. **The interface was rebuilt as a designed product on 2026-11-17** ([ADR-0037](adr/0037-the-interface-is-designed-before-its-pages.md)): React/TypeScript under `web/`, built into the package and committed so `pip install` alone still runs it; an application shell with a ⌘K command palette over 41,698 securities, a left rail, selected light/dark and a density toggle; a validated colour palette and a productive type scale as tokens. **The information architecture follows the data rather than the code**: roughly thirty tables are declared and hold zero rows in every database, so Portfolios, Patterns, Breakouts, Strategies and the Screener are a **"Not yet produced"** area naming what each needs, not screens over nothing. The project's absence fields — `missing`, `unresolved`, `caveats`, `refused` — are components with the weight of results, and five invariants (no write, no verdict, no raw hex, no score rounded to zero, `missing` above results) are now mutation-tested. **The nightly capture record now has a surface** (`--forward`), reporting liveness as the age of the most recent ask rather than as a count — a scheduled job does not crash, it stops. **The Securities view gained its Provenance tab** — ticker intervals with the filing text that bound each symbol to a CIK, corporate-action counts, and the splits the corpus had to settle, with the `sec_company_tickers` read rule travelling beside them. **The walk-forward grid has a surface** — 26 in-sample windows paired with their own out-of-sample tests, which `/runs` could list and not structure because the pairing lives only in the run name. Building it surfaced a live trap recorded in [`EDGE_RETAINED_MEAN_2026-11-17.md`](EDGE_RETAINED_MEAN_2026-11-17.md): the **mean** of `edge_retained` reads **4.21** against the approved 0.5 bar while **eight of twenty-one windows lost money out of sample**, because the ratio divides by an in-sample CAGR and one window with 0.51% drags the mean from 0.70 to 4.21. The metric and the threshold are untouched; **the owner decided on 2026-11-17 to assess the criterion on the share of windows clearing the bar rather than on the mean** ([ADR-0038](adr/0038-count-the-windows-not-the-mean.md)), which introduces no number that was not already approved — 0.5 does both jobs. The honest reading of this record is **13 of 21 resolved windows (62%)**, with 8 losing money out of sample. **Re-run 2026-11-29 with the crossover split fix** ([`SPLIT_FIX_RERUN_2026-11-29.md`](SPLIT_FIX_RERUN_2026-11-29.md)): **13 of 22 (59%)**, 8 still losing out of sample; the 2003-2019 decision record moves from 2.05% to 3.82% a year on the same code, still far below the random arm's 7.77%. **The Securities view gained its Overview tab** — the price history, on either basis with the difference stated, on a log or linear axis, with every split marked: on the raw series they explain the cliffs and on the adjusted one they explain why there are none. The line is sampled for drawing and the extremes are measured over every row, so a sampled chart cannot misreport a high it skipped. **The Securities view gained its Fundamentals tab** — the as-filed annual spine, first-filed values with the date each became public, revenue coalesced across the ASC 606 rename and pre-2013 periods marked as not point-in-time. Building it found two defects by display rather than by test: querying `duration_qtrs = 4` for every line removed the entire balance sheet, since a balance is an instant and not a flow; and fixing that exposed a second, where instants on quarter ends and flows on fiscal-year ends produced columns whose holes were an artefact of the join. **A read model now serves every list** (`tradeit corpus build-summary`): 17,431 securities searchable in ~85ms against the 2m31s a live scan costs. **The Securities view is complete at five tabs** — Overview, Valuation, Fundamentals, Filings and Provenance. The Filings tab answers completeness rather than listing: it reports which of the four seeding routes supplied the issuer and compares the last filing against the last traded session, because a record that stops is not a company that stopped filing. **Opportunities is built (2026-11-28)**: the nightly paper run records what its rule held for every stock it watches (`rule_observations`), and the screen reads it beside what the book did -- signalled, nearest to a signal, already above, not considered and why -- with the rule called unproven first and volatility shown as evidence in both directions ([`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), last addendum). **Ask is built (2026-11-29)**: the first slice of the onboard assistant answers "why did the paper book buy, sell or refuse this" -- and "what did it make of this stock at that close" -- from the book's own rows, every sentence citing the row it came from and what the record cannot say listed rather than supplied. Building it found the book discarding every sale's reason; each order now carries it ([`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), last addendum). **The Retirement books reached Opportunities, Ask, Strategies and the stock pages on 2026-12-15**, and the robustness record its own connection (`--walkforward`) on 2026-12-15 ([`UI_OVERHAUL_2026-12-08.md`](UI_OVERHAUL_2026-12-08.md)). **Company news is built (2026-12-16)**: the nightly job records what each watched company reports to the SEC, with the instant it became public, and Today and the stock page show it beside the holdings it concerns (`src/tradeit/forward/announcements.py`; [`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), last addendum). It is the companies' own filings only: press, sentiment and attention are not built. **Each stock is compared with its industry (2026-12-21)**: an Industry tab on the stock page places it among the companies sharing its SEC industry code -- price change over three and twelve months, revenue growth, free cash flow yield, price to earnings, price to book and size -- by rank and against the median company, with no verdict, and Today groups each portfolio's holdings by the SEC division its risk checks read, with each company's own industry beneath. The figures are prepared once per corpus load (`tradeit corpus build-industry`, `src/tradeit/research01/industry.py`) and the industry names are the SEC's published list ([`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), addendum 2026-12-21). **Company names are the ones each stock traded under (2026-12-22)**: today's for a stock that still trades, the one before its last day for one that stopped, from every name in the EDGAR full-index (`tradeit corpus build-names`); search matches any of them ([`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), addendum 2026-12-22). **Share-based figures are withheld for foreign companies (2026-12-22)**: a company filing as a foreign one or incorporated abroad often trades here as depositary receipts, and its filed share count, of its own shares, made Akari Therapeutics a $1 trillion company; market value and every figure per share are now computed only where the filings show a domestic company or the latest annual report's cover shows what trades under the stock's symbol, at the depositary ratio it states (`tradeit corpus fetch-covers`, `build-domicile`; [`PRODUCT_GAP_2026-11-28.md`](PRODUCT_GAP_2026-11-28.md), last two addenda). **Still owed:** a read model for anything that lists, press news and attention, and the rest of the onboard assistant -- why a ticker scores as it does, what changed since yesterday, which regime was active. News is separately gated below |
| 11 | Paper trading execution | **Closed 2026-10-18**, three days ahead of target — [`PHASE_11_AUDIT_2026-10-18.md`](PHASE_11_AUDIT_2026-10-18.md) and its **three addenda**. `src/tradeit/execution/` — paper broker, execution service, journal, live-shaped session. The audit *opened* by finding the named components absent, then they were built the same day and paper/backtest equivalence was demonstrated order by order, 1,457 of 1,457 fills agreeing. **What the closure deliberately does not claim**: no live adapter exists, so "paper and live share a code path" is demonstrated for one venue and asserted for the other |
| 12 | End-to-end validation & production readiness — **includes the Profitability & Readiness framework and the governed research loop** | **Audited 2026-10-18** — [`PHASE_12_AUDIT_2026-10-18.md`](PHASE_12_AUDIT_2026-10-18.md), with a 2026-10-23 addendum. `src/tradeit/readiness/` — criteria with sourced thresholds, promotion as a conjunction, demotion as a disjunction, decay detection. **Demotion is now defined** ([ADR-0029](adr/0029-demotion-needs-two-tests.md)) and the hurdle criterion asks the ledger rather than a constant. **Every threshold is now approved** — three were settled 2026-10-23 by expressing each as a test against something already written ([ADR-0029](adr/0029-demotion-needs-two-tests.md), [ADR-0031](adr/0031-a-bar-is-a-test-not-a-number.md)) and the fourth, a judgement about tolerable fragility that could not be derived, by the owner on 2026-11-15 ([ADR-0034](adr/0034-half-the-edge-must-survive.md)). Promotion is blocked only by missing evidence, never by a missing decision. **Still owed** per the audit's own status: live-system monitoring and incident response, which cannot honestly be written before there is a live system, and the governed research loop |
| — | **News-driven signals** | **Not started, and separately gated.** Requires `research-01`, a backtester, and a news source with honest publication timestamps. Distinct from the *observational* news dashboard in Phase 10 |
| — | **Live trading** | **Outside the roadmap.** Disabled until separately and explicitly authorised after successful paper trading and validation |

Phases are gated: each ends with a written report, and the next does not start
until explicitly authorised.

> **Historical note.** Two earlier numbering schemes appear in the Phase 1 and
> Phase 2 reports, which were written before this roadmap was fixed. Where they
> conflict, this table wins. Those documents carry pointers here.

---

## Phase 1 — Causal / point-in-time data foundation ✅

Bitemporal storage, the as-of clock, exchange calendar, provider protocols,
ingestion with quarantine, synthetic provider, migrations, CI.
See [`PHASE_01.md`](PHASE_01.md).

## Phase 2 — System architecture & data design ✅

Complete technical architecture, the 41-table schema **as it stood at Phase 2**
validated against PostgreSQL 16 with partitioning, six provider interfaces, the
domain interface set, content-addressed reproducibility, versioned
configuration, 22-job schedule. Later phases added to it: the current count is
**76**, measured from `tables.py`. See [`PHASE_02.md`](PHASE_02.md) and
[`ARCHITECTURE.md`](ARCHITECTURE.md).

## Phase 3 — Market analytics foundation ✅

The causal feature layer everything above it depends on: 58 causal
indicators, causal multi-timeframe construction, multi-benchmark relative
strength, sector strength, market breadth, a transparent market-regime
classifier, a volatility-regime model, and a formal feature registry.

See [`PHASE_03.md`](PHASE_03.md) and [`ANALYTICS.md`](ANALYTICS.md).

## Phase 4 — Pattern recognition ✅

Twelve causal chart-pattern families with declared contracts, a lifecycle, an
append-only history, a relationship taxonomy, human-labelling infrastructure, an
integrated scanner and multi-timeframe support. Produces structural pivot and
invalidation levels — emphatically not stops, which belong to a position.

Answers one question: *does this structure resemble a valid bullish chart
pattern, and how good is it?* It does not judge breakouts, generate trades or
rank candidates.

See [`PHASE_04.md`](PHASE_04.md), [`PATTERN_ARCHITECTURE.md`](PATTERN_ARCHITECTURE.md)
and [`PATTERN_VALIDATION.md`](PATTERN_VALIDATION.md).

*Consumes from Phase 3:* rolling highs/lows, ATR and range contraction, volume
contraction, distance-from-high, moving-average structure.
*Still open:* real-market validation. The corpus is synthetic, and synthetic
data establishes code properties rather than market accuracy
([ADR-0018](adr/0018-synthetic-data-limits.md)). Cross-family score calibration
does not exist and needs labelled real data.

## Phase 5 — Breakout detection & confirmation

Approach, testing, penetration, close, confirmation, retest, rejection, failure
and expiry — thirteen states with a constrained machine between them. The
distinction between *closed above* and *confirmed* is the difference between
buying breakouts and buying failed breakouts, and the distinction between
*failed* and *expired* is what stops non-events inflating the failure rate.

Four numbers per event, deliberately not one: breakout quality (frozen at the
breakout bar), confirmation score (accumulating after it), evidence coverage and
identification confidence. Three confirmation paths — momentum, retest,
acceptance — under three evidence profiles that describe how much evidence is
wanted and say nothing about risk.

Answers one question: *what is price doing relative to an established structural
boundary, and how convincing is that behaviour?* It does not decide whether to
buy anything, and holds no field in which that answer could be recorded.

See [`PHASE_05.md`](PHASE_05.md), [`BREAKOUT_ARCHITECTURE.md`](BREAKOUT_ARCHITECTURE.md)
and [`BREAKOUT_VALIDATION.md`](BREAKOUT_VALIDATION.md).

*Consumes from Phase 3:* relative volume, volatility regime, relative strength,
market regime.
*Consumes from Phase 4:* the pattern's resistance boundary, its confidence and
touch count, and the lifecycle state that says whether it is still live.
*Still open:* real-market validation, unchanged from Phase 4 and now the binding
constraint on the platform. The known weakness worth carrying forward is that the
engine cannot distinguish a genuine level from an arbitrary line — quality and
confidence discriminate, the state alone does not.

## Empirical data access & validation gate

Not a numbered phase: a stop placed between Phase 5 and Phase 6 to prevent
another analytical layer being built on exclusively synthetic data.

Two things came out of it. The weakness carried forward from Phase 5 — that
`CONFIRMED` does not discriminate while the evidence does — became an
architectural invariant: no breakout state, by itself, authorizes a trade, an
opportunity, a position or an allocation. `EvidenceBundle` carries every field a
downstream stage needs and deliberately has no aggregate; `BoundaryKind` records
where a level came from and refuses to let a manual one claim to be structural;
the production monitor accepts only structural boundaries from three pattern
states. See [`ADR-0025`](adr/0025-breakout-state-is-not-trade-eligibility.md).

And the complete offline path for real data: a package format defined by meaning
rather than by vendor column names, a four-stage import that discards nothing and
records every change it makes, a point-in-time layer that will not let a quarter
become knowable on the day it ends, and an 18-check validation harness that
reports blocked checks before passed ones and refuses to compute a performance
statistic.

**Outcome B.** Provider egress is denied in the build environment, so no
empirical result is claimed and none is fabricated. See
[`PHASE_05_GATE.md`](PHASE_05_GATE.md) for what remains blocked and
[`DATA_REQUIRED.md`](../DATA_REQUIRED.md) for what to supply.

## Phase 6 — Fundamentals & earnings quality

Growth, quality and balance-sheet screens on as-filed data, with
REIT-appropriate metrics for REIT-tagged instruments. Earnings surprise and
revision history.

*No longer blocked by the vendor decision.* EODHD is subscribed and supplies
prices and corporate actions; SEC EDGAR supplies identity, filing dates and the
delisting denominator, free. **The fundamentals are imported**:
`security_fundamental_facts` is populated from the Financial Statement Data Sets
(effectively from 2011Q3). An earlier version of this paragraph said the table
was empty; it was corrected on 2026-09-18 against a measurement, and the count is
deliberately not written here -- measure it. **They have now been measured as
signals** (`SIGNAL_SCOREBOARD.md` §40 at 63 sessions, §41 at twelve months,
2026-09-18): earnings surprise, gross profitability, asset growth and accruals,
point-in-time. None passes, and all four are closed on this corpus. Earnings
surprise misses only on significance at both horizons. What the phase still
owes needs information the corpus lacks: analyst consensus for a true earnings
surprise and revision history, shares outstanding for value, and REIT metrics. See
[`VENDOR_EVALUATION.md`](VENDOR_EVALUATION.md) and
[`PHASE_06_IMPROVEMENT_PLAN.md`](PHASE_06_IMPROVEMENT_PLAN.md).

## Multi-Timeframe & Portfolio Mandate Architecture

**Not a numbered phase**, following the precedent of the empirical gate above.
The canonical numbering is untouched and Phases 3, 4 and 5 are not renumbered.

TradeIt is not one strategy on one timeframe. It will manage **three portfolio
mandates at materially different horizons** — Day, Swing and Retirement — each
with its own timeframe hierarchy, holding horizon, risk model, backtest, KPIs and
capital-graduation criteria.

The core principle: **a security has no global state.** There is no
`breakout = true`. State is scoped by `instrument × timeframe × analytical
episode`, and a security that is in a Monthly uptrend, a Weekly breakout, a Daily
retest and a 5-minute pullback is exhibiting four independent causal
observations, not four contradictions.

*Placement:* **may overlap Phase 6**, and in the data dimension it must — the
corpora being specified now have to serve every mandate, not only the swing one.
**Must complete and validate before Phase 7**, because opportunity scoring is the
first stage that would blend timeframes into a ranking, and blending them before
the populations are separated is the error the whole design exists to prevent.

*Data consequence:* two corpora, not one. `research-01` stays daily, 1998+,
survivorship-safe, serving Swing and Retirement. A separate `intraday-01` —
1-minute base, a shorter high-quality window, expected to be survivorship-biased
and labelled as such — serves the Day mandate and the Swing mandate's triggers.

*Does not include:* the multi-timeframe coordinator's logic, any claim that
timeframe alignment is profitable, or any combined cross-timeframe score.

`full-01` remains the validated **Daily** machinery baseline. Future timeframe
expansion gets separate derivation runs and corpora, and must independently pass
the same causality and provenance gates Daily passed.

See [`MULTI_TIMEFRAME_MANDATES.md`](MULTI_TIMEFRAME_MANDATES.md).

## Strategy Definition / Builder Architecture

**Not a numbered phase.** Same precedent as the two gates above; Phases 3, 4 and
5 are not renumbered.

TradeIt must not be a collection of hard-coded strategies. Strategies must be
**created, edited, versioned, backtested, paper-traded, compared, promoted and
retired** — eventually through the dashboard, without writing Python.

A strategy is a **versioned declarative object composed from capabilities the
platform already has**: universe, timeframe hierarchy, regime requirements,
fundamental filters, indicators, patterns, breakout confirmation, entry, sizing,
stops, exits, portfolio risk and execution assumptions — each a *reference into
an existing engine*, never a reimplementation.

*Placement:* **after the multi-timeframe gate, before Phase 7.** Phase 7 is the
first stage that ranks anything, and "portfolio fit" is meaningless without a
strategy object to fit to. Ranking before strategies are first-class would bake
one implicit hard-coded strategy into the ranking layer — the exact outcome this
milestone exists to prevent. It follows the multi-timeframe gate because a
strategy's timeframe hierarchy is part of its definition.

*The governing constraint:* the builder is an orchestration and definition layer,
**not a loophole**. A strategy definition cannot bypass point-in-time reads,
`knowledge_time` provenance, causal detection, the completed-bar rule,
survivorship eligibility or timeframe eligibility. If a strategy could express
something the engines refuse, the expression is the bug.

*Lifecycle:* `DRAFT → VALIDATED → BACKTESTING → OUT_OF_SAMPLE_TESTING →
PAPER_TRADING → ELIGIBLE_FOR_CAPITAL → LIVE → PAUSED → RETIRED`, with the gates
operating on strategy **versions**. An edit creates a new version and drops it
back to `DRAFT`; it does not inherit its parent's evidence. **No strategy becomes
LIVE because a backtest was profitable**, and live trading remains behind the
[ADR-0004](adr/0004-live-trading-safety-interlock.md) interlock regardless.

*Does not include:* any implementation, any authored strategy, any threshold, any
profitability or comparison metric.

See [`STRATEGY_BUILDER.md`](STRATEGY_BUILDER.md).

> **Delivery overlay, 2026-10-17.** Phases 7–12 below are unchanged in number,
> scope and intent. [`DELIVERY_PLAN_2026-10-17.md`](DELIVERY_PLAN_2026-10-17.md)
> separates them into a **dated engineering track** (target: paper-trading-ready
> **2026-12-12**, with Phase 9 first because it serves both tracks, and Phase 10
> deliberately deferred as non-gating) and an **undated research track** carrying
> a 20-trial budget and a stopping rule. The platform's completion does not
> depend on a strategy being found.

## Phase 7 — Opportunity scoring

Three distinct scores, deliberately separated:

1. **Standalone Opportunity Score** — how good is this setup, in isolation?
2. **Portfolio Fit Score** — how well does it fit *this* portfolio right now?
3. **Final Portfolio Opportunity Score** — the combination that ranks capital.

The separation is the point: a great stock the portfolio already effectively
owns three times over is not a great trade.

**Score 3 has occupied the allocation seat since 2026-10-18** — ADR-0027,
measured in `SIGNAL_SCOREBOARD.md` §57. An earlier version of this entry said it
had never run, which was wrong: I had measured the stored decision record, which
one script produced with `DiversityAwareRanker`, and concluded about the system.

**What was missing is narrower: the fit's refusals did not survive the call.**
`OpportunityFitRanker.rank` computed a `PortfolioFit` and its `VetoReason`s per
candidate and returned neither, so nothing downstream could name a veto. Of the
804 refusals in `decision_record_2003_2019.sqlite`, measured 2026-11-19, **not
one names a `VetoReason`**: 504 say `sizer`, 274 `max_positions`, 26
`sector_exposure`, and all 804 record `score = 0.0` in place of the candidate's
own score.
`tradeit plan` and `GET /plan` now run the path end to end for one horizon and
one session — the first command, route or screen to do so — and **a refusal
names every limit that bound it and the standing it would have had**
([ADR-0039](adr/0039-a-refusal-must-name-the-limit-that-caused-it.md)).
**Still owed:** no table stores a fit, a veto or a slate — refusals are
reported, not persisted — and four declared risk rules remain uninstalled, each
reported absent rather than silently skipped. Nothing here is evidence of
profitability: the slate ranks on a signal with no validated portfolio edge,
and every plan says so beside its numbers.

## Phase 8 — Portfolio construction, risk & compounding

Risk-based sizing, portfolio heat, correlation and sector limits, allocation
ranking, stops and trailing, pyramiding, capital recycling. Compounding is a
property of this loop rather than a separate feature.

**Measured 2026-11-19.** The cycle runs and its plan is served. **The
portfolio itself is declared by the operator, not persisted**: `portfolios`,
`positions`, `risk_snapshots` and `portfolio_snapshots` have no writer anywhere
in `src/tradeit`, and every run hardcodes `portfolio_id=1` pointing at a row
that does not exist. Reading holdings from those empty tables would produce a
confident plan for an empty portfolio, so a declaration file is read instead and
the screen says so. **Still owed:** writers for those four tables —
`PortfolioSnapshot`'s columns already match `CyclePlan.projected` field for
field, which is the smallest honest first one — and the four uninstalled risk
rules, which change what a backtest measures and so need an explicit scoped
proposition. Trailing stops have never engaged in any run: the rung requires an
ATR and no caller supplies one.

## Phase 9 — Portfolio backtesting & Monte Carlo

Event-driven backtester that advances a clock and calls the same components as
live. Walk-forward, Monte Carlo on trade sequence and parameter perturbation,
attribution by factor, sector and regime. Needs its own overfitting controls.

### Signal research and indicator ranking

**Read [`RESEARCH_FRONTIER_2026-11-21.md`](RESEARCH_FRONTIER_2026-11-21.md)
before proposing another signal test.** Twenty-nine indicator arms, nine
signals, four fundamentals, eight swing indicators and three chart patterns
have been measured on daily US equity bars, and **every line is closed by a
stop rule written at the time**. One signal survives as a signal (§35) and
nothing survives as a strategy. The hurdle is |t| > 2.6587 after trial 145
(§59) and rises with each trial, so a thirtieth arm inside the same frame spends
evidence to re-ask an answered question. What the record names as still open is
intraday bars, a different market, or the short side.

**The owner closed the search inside that frame on 2026-11-26**
([ADR-0040](adr/0040-the-signal-search-is-answered.md)): no further trial
without new information, and effort moves to the platform.

**The target for now is the market's return with smaller losses** (the owner,
2026-12-07, [ADR-0042](adr/0042-aim-for-the-market-return-with-smaller-losses.md)):
every result is shown by its return *and* its worst fall against plain holding
over the same window, in both decades the corpus tests. Beating the market is
deferred until new information, including what the running application and its
backtests turn up.

**Which indicators actually predict anything, at which horizon, in which
regime.** Not a display feature — a measurement. It lives here rather than in
Phase 7 because it needs exactly the machinery Phase 9 builds: out-of-sample
separation, walk-forward windows, realistic costs and a baseline to beat.

Every study must state its **target** before it runs — next-day return, 5-day
excess return, breakout success, probability of stop before target, 3-month
return. "Will the stock go up" is not a target, and on a multi-timeframe platform
it is not even a question.

Two results are wanted and are different: whether a signal is *statistically*
detectable, and whether it survives spread, slippage, fees and turnover to be
*economically* useful. A signal can pass the first and fail the second, and only
the second matters. Every candidate is compared against simple baselines — buy
and hold, the benchmark, a moving-average rule, a naive classifier — and a
sophisticated model that cannot beat them robustly is not promoted for being
sophisticated.

*Feeds:* Phase 7's scoring weights. Those weights are config-driven and
content-hashed (ADR-0008), so Phase 7 can ship with declared, transparent,
**unvalidated** weights and have them replaced by measured ones later without a
code change. **This ordering is deliberate and the tension is real:** ranking
before the research exists means the first weights are judgement, not evidence,
and they must be labelled as such wherever they appear.

*Deliberately excluded:* machine learning, per the standing position below.

## Phase 10 — Dashboard / research interface

FastAPI service and dashboard over produced results. See [`API.md`](API.md).

**Measured 2026-11-19: the dashboard opens on the portfolio, not on a search
box.** The first version opened on Securities, which made it a stock research
browser — every view answered *"is this a great stock"*, and none answered the
question that may authorise a trade. `GET /plan` and the view over it show, per
horizon and never merged, what is held, what would be bought or sold with the
constraint that sized it, and **what was refused and by which limit**. Controls
that cannot fire are listed rather than omitted, measured from the cycle's own
wiring, because a page showing only what fired looks identical to one where
everything was armed.

Four capabilities belong here and are recorded so they are not forgotten:

**Multi-horizon per-ticker panel.** One security, three independent
conclusions — Day, Swing, Retirement — each with its own supporting and
contradicting factors. A stock may be attractive long-term and unattractive as a
swing; that is information, not a contradiction. **There is no global buy/sell
score**, and the panel must not compute one. This depends on the multi-timeframe
gate above, which is what makes the three horizons separate populations rather
than three labels.

**Valuation and the undervalued / fairly valued / overvalued callout.** A short
human-readable verdict when browsing or selecting a name, backed by multiples,
the security's own valuation history, and sector-relative comparison. **The
callout is never shipped without the reasoning that produced it** — a one-word
label with no visible methodology is an opinion wearing a badge, and it would be
acted on far more confidently than its evidence deserves. Depends on Phase 6
fundamentals.

**Live news, sentiment and attention.** Which names are being mentioned most
right now, with what sentiment, across news and social feeds; and tracked
coverage for names a strategy has selected. This is *observational* and
present-tense: it makes no historical claim, so it carries none of the
look-ahead risk that gates news-driven signals below. Engagement — reposts,
views, velocity — is displayed as **attention, never as truth**: it is
purchasable and adversarial, and popularity is not evidence about a company.
**This surface has no trading authority.**

**Onboard AI assistant.** An assistant inside the platform that answers *why*:
why this ticker scored as it did, what supports the swing signal, what
contradicts the long-term thesis, which indicators mattered, what changed since
yesterday, why a trade was entered or rejected, what regime was active, which
portfolio constraint applied. It **operates over the platform's own structured
data and provenance and explains decisions the system actually made** — it never
invents a reason. If the system cannot reconstruct why something happened, the
correct answer is that it cannot, and the assistant says so. This is why the
explainability requirements in Phases 4, 5, 7 and 8 are load-bearing rather than
decorative: the assistant is only as honest as the record beneath it.

## Phase 11 — Paper trading execution

Cost and fill models, paper broker, execution service with reconciliation,
trade journal, running on the live code path with a simulated venue.

**Running forward since 2026-11-27**
([`PAPER_FORWARD_2026-11-28.md`](PAPER_FORWARD_2026-11-28.md)): the swing paper
book decides one session a night inside the capture job, on the corpus spliced
to the forward record, and survives every restart with its orders in flight
(`PLAN_FROM_BOOK_2026-11-26.md`). The strategy is the unvalidated baseline; the
book is evidence that the machinery operates, not that anything is profitable.

## Phase 12 — End-to-end validation & production readiness

Full-pipeline validation, operational runbooks, monitoring, incident response,
strategy-decay detection, and the evidence required before live trading could
even be discussed.

### The Profitability & Readiness framework

The question this phase exists to answer is not "did the backtest work". It is
**"is this good enough to trust with money, and how would we know if it stopped
being?"**

The measurement contracts already exist: `tradeit.backtesting.base.PerformanceMetrics`
declares total return, CAGR, max drawdown and its duration, Sharpe, Sortino,
Calmar, win rate, profit factor, expectancy in R, average win and loss in R,
trade count, exposure, turnover and benchmark return — with
`statistically_meaningful` (at least thirty trades) and `trustworthy` (completed,
no data caveats, and meaningful) as explicit guards. **What does not exist is the
framework that turns those numbers into a decision**, and it is the deliverable
here.

**No single metric decides readiness**, and no threshold in this framework may be
chosen after seeing the result it would judge. Beyond the headline ratios it must
consider performance by regime, by year and by sector; out-of-sample degradation;
walk-forward consistency; slippage and transaction-cost sensitivity; capacity and
liquidity; concentration; correlation with strategies already running; and
paper-versus-backtest divergence.

Promotion runs `DRAFT → RESEARCHED → VALIDATED → PAPER → LIMITED_LIVE → LIVE`
with explicit criteria at each step and **explicit demotion criteria too** —
`DEGRADED`, `SUSPENDED`, `RETIRED`. A strategy that decays comes back down. The
exact state names are the strategy builder's to settle; the governed promotion
*and demotion* is the requirement.

**Risk controls sit outside a strategy's reach.** Maximum position, portfolio
exposure, daily loss, drawdown, per-strategy allocation, sector concentration,
correlation limits, kill switch, stale-data protection, duplicate-order
protection and execution reconciliation are enforced above the strategy, not
configured by it. Their values need approval and are not inferred.

### The governed research loop

Research continues after deployment, and must not be allowed to quietly rewrite
what is running. The loop is: hypothesis → backtest → out-of-sample validation →
failure-mode analysis → comparison against baselines → logged result → reject or
promote → paper → live-forward evaluation → only then consider promotion.

**The production strategy never mutates automatically because a fresh backtest
looked better.** Every candidate carries its reproducibility metadata — strategy
version, feature version, dataset version, universe definition, date range,
parameters, execution and cost assumptions, code version, result metrics — so no
result of the form "this made 42%" can exist without the means to reproduce it.

### Observability

The system must be able to reconstruct its own decisions: what data arrived,
which signal fired, which strategy version acted, which risk gate approved or
rejected, what order was submitted, what execution occurred, what P&L resulted.
**A live trading system that cannot explain what it did is not acceptable**, and
this is also the substrate the Phase 10 assistant answers from.

---

## News-driven signals

**Not a numbered phase, and separately gated.** Distinct from the observational
news and attention surface in Phase 10, which has no trading authority and can be
built with the dashboard.

A rule of the form "positive news triggers a trade" is not hard to write. Knowing
whether it works is the hard part, and it requires historical news carrying **the
instant each item genuinely became public**. News archives routinely serve
revised timestamps, backfilled articles, and sentiment scored later by models
that did not exist at the time. Backtested against that, a strategy appears to
react minutes before anyone could have read the story, and the resulting equity
curve describes a different universe — the same failure the importer already
refuses for fundamentals, where a row timestamped within a day of its own period
end is rejected outright and no flag relaxes it.

*Unblocked when all three hold:* `research-01` exists as a price spine to measure
reactions against; a backtester exists so a news rule can be tested rather than
asserted; and a news source with honest publication timestamps has been
identified and verified to the standard the fundamentals importer already
enforces.

**The third has begun, 2026-12-16, and does not yet hold.** The nightly job
records every 8-K and 6-K of the 195 watched companies with the instant it
became public, from the SEC itself (`src/tradeit/forward/announcements.py`). It
is a record of *kinds* of event from regulatory filings, about a year deep, for
companies listed today: enough to show beside a holding, and not a history a
rule could be tested on. No trial is registered on it and none is proposed.

*Engagement signals* — reposts, views, attention velocity — carry an additional
problem the price and fundamental data do not: they are **purchasable and
adversarial**. They are admissible as a measure of attention and never as
evidence about a company.

---

## Live trading

**Not a roadmap phase.** It remains disabled by the interlock in
[ADR-0004](adr/0004-live-trading-safety-interlock.md) and becomes possible only
after Phase 12, on separate and explicit written authorisation. Completing every
phase above does not by itself authorise it.

## Deliberately unscheduled

**Machine learning.** Worth adding when a rule-based baseline shows a validated
edge across several hundred out-of-sample trades. Introduced earlier it mostly
launders look-ahead bias into a plausible score. The schema is ready
(`model_metadata` with training-window constraints); nothing else is.

**News and sentiment** were listed here until the requirement was separated into
its two halves, which turned out to be a scheduling question rather than a
capability question. The *observational* surface — what is being mentioned, with
what sentiment, right now — makes no historical claim and is scheduled in
Phase 10. The *signal* half is scheduled above under News-driven signals, behind
three explicit conditions. Interfaces and storage exist; nothing consumes them
yet, and the `NewsProvider` protocol is still unimplemented by any adapter.
(Company filings, recorded since 2026-12-16, have their own tables and do not go
through it: an 8-K has item numbers and no headline.)
