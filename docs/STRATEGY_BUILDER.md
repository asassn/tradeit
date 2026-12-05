# Strategy Builder / Strategy Definition Engine

**Design and mandate only. Nothing implemented, no strategy authored, no
threshold tuned, no profitability computed, no live-trading logic written.**

TradeIt must not be a collection of hard-coded strategies. It must let strategies
be **created, edited, versioned, backtested, paper-traded, compared, promoted and
retired** — eventually through the dashboard, without writing Python.

---

## 1. The core idea

> **A strategy is a versioned declarative object composed from capabilities the
> platform already has.**

Not a script. Not a subclass. A *definition* that names which universe, which
timeframes, which detectors, which confirmation rules and which risk model to
compose — and which the existing engines then execute.

The distinction matters for one specific reason: **a script can bypass the
causality guarantees; a declaration cannot.** Every rule TradeIt has accumulated
about point-in-time reads, knowledge time, completed bars and corpus eligibility
lives in the engines. A strategy that *describes* what it wants inherits those
rules. A strategy that *executes its own logic* is a hole in them.

### It composes; it does not reimplement

The builder must call the same indicator, pattern, breakout, fundamentals and
multi-timeframe engines built elsewhere in TradeIt. A strategy that computes its
own RSI, or its own bull-flag geometry, is a second implementation that will
drift from the validated one and produce numbers nobody can reconcile.

---

## 2. Declarative structure

```
STRATEGY
├── mandate                    day | swing | retirement
├── universe
│   ├── exchanges
│   ├── market-cap range
│   ├── sectors / industries
│   ├── liquidity constraints
│   ├── price constraints
│   └── survivorship / data eligibility
├── timeframe hierarchy
│   ├── context timeframe(s)
│   ├── setup timeframe(s)
│   └── trigger timeframe(s)
├── market regime requirements
├── fundamental filters
├── technical indicators
├── pattern requirements
├── breakout / confirmation requirements
├── entry rules
├── position sizing
├── stop / invalidation rules
├── profit-taking / exit rules
├── portfolio-level risk constraints
└── execution assumptions
```

Every branch is a *reference into an existing engine*, not an inline
implementation:

| branch | resolves against |
|---|---|
| universe, survivorship eligibility | `CapabilityIndex`, `SurvivorshipStatus`, corpus classification |
| timeframe hierarchy | `Bartimeframe`, the mandate hierarchies in `MULTI_TIMEFRAME_MANDATES.md` |
| indicators | the Phase 3 feature registry |
| patterns | the Phase 4 detector registry and its `SUPPORTED_TIMEFRAMES` |
| breakout / confirmation | the Phase 5 lifecycle, evidence profiles and confirmation paths |
| fundamentals | the three-date rule; `knowledge_time`, never `period_end` |
| stops / invalidation | structural levels from patterns — *levels*, which are not stops until a position owns them |
| regime | the Phase 3 regime classifier |

**A strategy may only reference what the registries already declare.** A
definition naming an indicator that does not exist, or a detector on a timeframe
its family is not defined for, is invalid — the same refusal
`registry.supports()` already performs, one layer up.

---

## 3. Versioning and reproducibility

Every strategy carries:

```
strategy_id            stable across versions
strategy_version       monotonic; an edit creates a NEW version
created_at
definition_hash        content hash of the full definition
data_snapshot / corpus which corpus, at which snapshot digest
feature_engine_version
detector_versions      per detector, as the Phase 4 baseline already pins
parameter_values
mandate
eligible_timeframes
```

**Editing a strategy creates a new version. History is never mutated in place.**

Every backtest and every paper-trading result references the exact immutable
strategy version that produced it. This is the discipline `scan_runs`,
`config_digest` and `data_snapshot_digest` already implement for scans — the
strategy layer inherits it rather than inventing a parallel scheme, and
`0012_run_scoped_derivation` is the precedent for making it an isolation boundary
rather than a label.

---

## 4. Research governance — the builder is not a loophole

**A strategy definition cannot bypass any existing rule.** Named explicitly so
this cannot erode:

| rule | still applies |
|---|---|
| point-in-time reads | `WHERE knowledge_time <= :as_of`, always, no second path |
| `knowledge_time` provenance | never derived from `period_end`; never manufactured |
| causal indicator computation | Phase 3 |
| causal pattern detection | Phase 4; `structure_known_through` |
| breakout lifecycle causality | Phase 5 |
| completed-bar rule | historical detection sees `COMPLETE` bars only |
| survivorship / data eligibility | corpus classification and its prohibited-conclusion table |
| timeframe eligibility | per-detector and per-mandate |
| no state authorises a trade | `ADR-0025`: `EvidenceBundle` carries evidence and has no aggregate |

The builder is an **orchestration and definition layer**. If a strategy could
express something the engines refuse, the expression is the bug.

---

## 5. Lifecycle

```
DRAFT
  └─ validated against the registries: does everything it references exist?
VALIDATED
  └─ runs at all, on a corpus whose classification permits the claim
BACKTESTING
OUT_OF_SAMPLE_TESTING
PAPER_TRADING
  └─ on the live code path, simulated venue
ELIGIBLE_FOR_CAPITAL
LIVE
PAUSED
RETIRED
```

**The gates operate on strategy *versions*, not on strategies.** An edit drops
the new version back to `DRAFT`; it does not inherit the parent's evidence.

> **No strategy becomes LIVE because a backtest was profitable.**

That is the whole point of separating the states. Live trading additionally
remains behind the `ADR-0004` interlock and outside the roadmap.

### 5.1 What of this is enforced in code

`src/tradeit/strategy/lifecycle.py` carries the nine states and the transitions
between them. `StrategyConfig` was already the versioned, digest-identified
definition §2 and §3 describe; what did not exist was any notion of what a
version had *earned*, which is what makes the sentence above enforceable rather
than aspirational.

Three rules, each of which rejected a simpler shape:

**Promotion is one rung; demotion is any distance.** Evidence accrues one claim
at a time — passing out-of-sample says nothing about paper trading — so a
promotion that skipped a rung would assert a claim nobody tested. A demotion is
the opposite kind of fact: a contaminated backtest invalidates everything built
on it, so `LIVE → DRAFT` is a single legitimate move. Symmetric transitions
would have been simpler and would have left demotion too weak to express what a
discovered flaw means. `may_follow(BACKTESTING, LIVE)` refuses, and a test walks
every state to prove `LIVE` is reachable only from `ELIGIBLE_FOR_CAPITAL` or by
resuming a pause.

**Evidence is required to climb, and never inherited.** Every promotion carries
a citation; a demotion does not, because refusing to record a discovered flaw
until paperwork exists would leave a known-bad version at its old rung.
`StrategyVersion.edit` returns a **new version at `DRAFT` with empty history**,
since the parent's backtest was run on the parent's parameters. `has_reached`
is kept separate from `state` so a version demoted from paper trading stays
distinguishable from one that was never tested — a comparison that cannot tell
them apart treats a failure as a fresh start.

**`LIVE` is refused by default and cannot be argued into.** It requires a
`LiveAuthorisation`, which has no constructor that does not consult the
ADR-0004 interlock, and the interlock is *not* reimplemented — this module asks
`Settings` whether it passed. A test climbs every rung with a flawless record
and confirms the refusal still stands, because the interlock is not a function
of evidence.

`PAUSED` and `RETIRED` are deliberately off the ladder: they are not degrees of
earned evidence, and placing them on it would make "promotion to paused"
expressible. `mandate` is a field on the version rather than on a run, per §7 —
editing parameters does not turn a swing strategy into a day strategy.

### 5.3 `DRAFT → VALIDATED`, and what it caught

`src/tradeit/strategy/validate.py` performs §5's first gate — *does everything
it references exist?* — against three registries: `PatternType` for the
vocabulary, `DetectorRegistry` for what can actually be produced, and the
mandate for §7's rule that a strategy *may select within its mandate's eligible
hierarchy and not outside it*.

**The vocabulary is deliberately wider than the detector set.** Three storable
pattern types have no detector, because the enum must stay able to interpret an
old row whose family was later removed. Naming one in a strategy is still a
defect, and a distinct one: an unproducible pattern does not error, it silently
makes the strategy smaller and still reports a number.

**Decision timeframes and construction inputs are different questions.**
`enabled` and `intraday_enabled` are what the strategy decides on and the
mandate governs them; `base_timeframe` and `intraday_base` are what higher
timeframes are aggregated *from*. A swing strategy building 15-minute bars out
of 1-minute bars is not making a 1-minute decision, and 1m is outside the swing
mandate — so checking construction inputs against the mandate would forbid
building 15-minute bars correctly. They are checked only for existence and for
not being coarser than the group they build, **each paired with its own
group**: a first version pooled them and reported that a daily base could not
build 15-minute bars, which is neither its job nor true.

*What it found.* Run against the default `StrategyConfig`, all three mandates
refuse it, and every finding is real:

| mandate | why |
|---|---|
| Day | `timeframes.enabled` names `1w`, above its ceiling |
| Swing | `intraday_enabled` names `4h`, which §3.2 withholds |
| Retirement | `intraday_enabled` is entirely below its floor of `1d` |

That is the expected answer, not a bug to fix in the defaults: **there is no
mandate-scoped strategy configuration yet**, and the default is one generic
config while §7 says a version belongs to exactly one mandate. The defaults are
left alone deliberately — changing them is a strategy-parameter change and
needs a scoped proposition, not a commit.

**The swing baseline now sets its own** (version 2, 2026-11-29, approved by
the owner): it enables `15m` and `1h` intraday and not `4h`, and passes. The
defaults are still left alone, for the reason above -- see §8.

---

### 2.1 What the registries can and cannot refuse today

§2 requires that *a detector on a timeframe its family is not defined for is
invalid*. `validate.py` performs it via `timeframes_by_pattern()`, which unions
`SUPPORTED_TIMEFRAMES` across the detectors that emit each family — the
registry keys detectors, and a detector is not a pattern type.

**The checkable form is weaker than §2's wording, and deliberately so.** The
configuration pairs no pattern with a specific timeframe, so the rule the data
supports is that a family must be meaningful at *some* timeframe the strategy
decides on. Requiring every family at every timeframe would refuse a strategy
running cup-and-handle daily and bull flags intraday, which is correct practice
rather than a defect. When the configuration gains explicit pattern-timeframe
pairing, the stricter reading becomes expressible and should replace this.

**Indicators are not string references and so cannot dangle.** `IndicatorConfig`
declares periods on named fields — `rsi_period`, `macd_fast` — rather than
naming indicators to look up, so "an indicator that does not exist" is not a
reachable state and no registry lookup is invented for it. That changes if the
builder ever accepts indicator names as data.

---

### 5.2 The corpus condition on `VALIDATED`

The one condition §5 places between `VALIDATED` and the rungs above it is that
a version runs *on a corpus whose classification permits the claim*.
`src/tradeit/strategy/admissibility.py` applies it, and the line it draws is
**run versus believe**:

> A version **may enter `BACKTESTING`** on a survivor-biased corpus, because
> building and exercising the machinery is what that corpus is for. It **may
> not leave `BACKTESTING` upward**, because every rung above asserts that the
> results meant something.

That is a transcription rather than a decision. The threshold, the
classification and the sentence that lifts the rule are all already written:
*build the machinery on it; do not believe its numbers — the rule lifts when
the gate reaches `MATERIALLY_SURVIVORSHIP_CORRECTED` and a decision is recorded, and not before.* The gate read `PARTIALLY_SURVIVORSHIP_CORRECTED` from 2026-09-12 and the rule deliberately did not lift with it — see `EDGAR_DELISTING_DENOMINATOR.md` §7e.* A test
puts a 41% CAGR in the citation and confirms the refusal is unchanged, because
the refusal is about the corpus and not about the number.

Two things left out deliberately. **No finer gradation:** nothing says
`PARTIALLY_SURVIVORSHIP_CORRECTED` permits paper trading but not capital, and
inventing that distinction would be a backtesting assumption needing a scoped
proposition rather than a commit — so all three non-biased classes are treated
alike until somebody decides otherwise on purpose. **No corpus binding:**
a version is not tied to the corpus it ran on, because persistence does not
exist yet; the caller passes the classification it measured, and passing a
stale one is the failure this cannot catch. `CorpusAdmissibility.measured_at`
records the age so the staleness is at least visible.

Demotions are exempt. A biased corpus must never block recording that something
went wrong.

---

*Not included, per §6 and the placement note:* no thresholds, no comparison
metric, no claim about **when** a version deserves promotion. A state machine
that decided that would be inventing exactly the thresholds §6 says are not
computed yet. It decides only what may follow what.

---

## 6. Comparison and learning — architecture only

The platform should eventually compare strategy versions across regime,
timeframe, mandate, universe, expectancy, hit rate, drawdown, risk-adjusted
return, turnover, exposure, robustness, parameter sensitivity and out-of-sample
degradation.

**None of those is computed now, and none is computed by this document.**

The governing intent: **learn which strategy versions work under which
conditions, rather than collapsing everything into one global "best strategy".**
A single champion is the shape overfitting takes when a platform is asked for a
winner — and it discards precisely the conditional structure that the mandate
separation exists to preserve.

---

## 7. The three mandates are not one strategy with three holding periods

From `MULTI_TIMEFRAME_MANDATES.md`, and binding on the builder:

| | Day | Swing | Retirement |
|---|---|---|---|
| context | `1d` / `1h` | `1w` / `1d` | `1mo` / `1w` |
| setup | `1h` / `15m` | `1d` / `1h` | `1w` / `1d` |
| trigger | `5m` / `1m` | `1h` / `15m` | `1d` |

They may legitimately differ in timeframe hierarchy, signals, risk model,
execution assumptions, data requirements and performance gates. **A 5-minute bull
flag for the day portfolio is not the same statistical object as a daily bull
flag for the swing portfolio, and the two must never share a population.**

These hierarchies are **current architectural defaults**, not eternal strategy
thresholds. A strategy may select *within* its mandate's eligible hierarchy; it
may not select outside it. `4h` remains unadopted pending the decision recorded
in `MULTI_TIMEFRAME_MANDATES.md` §3.2.

### Worked shapes, illustrative only

```
"Daily Bull Flag Momentum"        mandate: day
  context  1d trend bullish; 1h relative strength above threshold
  setup    15m bull flag
  trigger  5m breakout; 1m volume confirmation
  risk     0.5% portfolio risk per trade
  stop     pattern invalidation, or an ATR-based rule
  exit     partial target + trailing stop

"3-Month Breakout Swing"          mandate: swing
  context  weekly trend + daily market regime
  setup    daily VCP / flat base / bull flag
  trigger  1h or 15m confirmation
  horizon  days to ~3 months

"Long-Term Compounder"            mandate: retirement
  context  monthly / weekly
  filters  quality / growth / value conditions on point-in-time fundamentals
  setup    weekly / daily accumulation or breakout
  horizon  months to years
```

**These are illustrations of the definition surface, not proposed strategies, and
no threshold in them is a recommendation.**

---

## 8. Future dashboard modules

Documented so the data model is designed for them. **Two are now built, in part** (2026-11-28): the Strategies screen is a first **Strategy Library** and **Strategy Detail** -- each definition, its fingerprint, its stage replayed from recorded promotions, the `DRAFT → VALIDATED` check run live, its evidence with caveats, and the paper books running it. The rest are not built, and the screen says so.

**Version 2 of the swing baseline (2026-11-29).** Version 1 failed its own
first gate: it took the engine defaults, which enable `4h`, and the swing
mandate does not admit it. The owner approved removing it. Version 2 sets
`intraday_enabled` to `15m`, `1h`, names version 1's digest as its parent, and
passes. **Nothing it trades changed, measured rather than argued**: nothing on
the strategy's path reads `intraday_enabled` (the rule reads daily bars), and a
paper book rebuilt from 2026-10-01 to 2026-11-27 on 195 names under each
version recorded identical orders, fills, journal, positions, snapshots and
risk snapshots -- 15 orders, 14 fills, 56 journal rows, 41 sessions -- with
only `risk_snapshots.strategy_config_digest` differing. The nightly book
records the new digest from its next session, so its history shows where the
definition changed. Rejected: changing `TimeframeConfig`'s default, which
would move the digest of every strategy and of every archived run that cites
one. Recording a promotion to `VALIDATED` is a separate claim and was not made.

**Recorded `VALIDATED`, 2026-12-02**, on the owner's approval. The citation
names the validator's empty findings for version 2's digest, and
`tests/unit/test_strategy_library.py` re-runs the gate for every recorded
`VALIDATED` row, so the row cannot outlive a definition that stops passing.
The rung claims what §5 says it claims and nothing more: the strategy still
earns less than cash, and no rung above it has been claimed.

| module | shows |
|---|---|
| **Strategy Library** | every strategy: status, version, mandate, timeframes, and eventually its performance evidence |
| **Strategy Builder** | the declarative editor; composition from registries |
| **Strategy Detail** | one version's full definition and its `definition_hash` |
| **Backtest Results** | results bound to the exact version and corpus that produced them |
| **Paper Trading** | live-code-path track record per version |
| **Strategy Comparison** | side-by-side across the §6 dimensions |
| **Promotion / Capital Gate** | the `ELIGIBLE_FOR_CAPITAL` decision, with its evidence |
| **Live Strategy Monitor** | running versions and their current state |
| **Retired Strategy Archive** | retired versions, never deleted |

---

## 9. What will eventually need to change

Assessed against the code as it stands. **Nothing is changed by this document.**

| # | area | change |
|---|---|---|
| 1 | `strategy/config.py` | `TimeframeConfig` and friends are engine configuration, not a strategy definition. A strategy definition is a new, versioned, content-hashed object; the existing config becomes one of its resolved *outputs*. **Begun 2026-11-28:** `tradeit.strategy.library` holds `StrategyDefinition` -- rule parameters, stop, engine config and mandate under one digest -- and the paper run builds from it. Kept in code rather than a table until definitions are created without code |
| 2 | new tables | `strategies`, `strategy_versions`, `strategy_runs`, and the promotion/gate evidence. None exist |
| 3 | `scan_runs` | already carries `config_digest`, `data_snapshot_digest`, `code_version`. A `strategy_version_id` joins naturally and is the obvious binding point |
| 4 | `registry.SUPPORTED_TIMEFRAMES` | already the per-detector eligibility mechanism. The builder needs the same shape per *mandate*, one layer up |
| 5 | mandate tables | do not exist — noted in `MULTI_TIMEFRAME_MANDATES.md` §9 item 13 and unchanged |
| 6 | `EvidenceBundle` | must stay aggregate-free. The builder must not become the place a combined score is finally computed |
| 7 | backtesting (Phase 9) | must take a strategy *version* as input rather than a config object |
| 8 | date-grained schema | the same intraday limitation recorded in `MULTI_TIMEFRAME_MANDATES.md` §9 applies to any day-mandate strategy |

---

## 10. Placement

**A named platform gate after the Multi-Timeframe & Portfolio Mandate
Architecture gate, and before Phase 7.** Not a renumbering; Phases 3, 4 and 5 are
untouched, following the precedent of the empirical gate and the multi-timeframe
gate.

The reason for *before Phase 7* specifically: **Phase 7 is the first stage that
ranks anything.** Opportunity scoring produces a Standalone Opportunity Score, a
Portfolio Fit Score and a combination — and "fit" and "combination" are
meaningless without a strategy object to fit *to*. Ranking before strategies are
first-class would bake one implicit hard-coded strategy into the ranking layer,
which is exactly the outcome this milestone exists to prevent.

It must follow the multi-timeframe gate because a strategy's timeframe hierarchy
is part of its definition, and the mandate hierarchies must exist before a
definition can reference them.

---

## 11. The builder's screens, and what a run costs (designed 2026-12-04)

The rules this section builds on are [ADR-0041](adr/0041-a-builder-run-is-a-registered-trial.md):
defining is free and measuring is a registered trial; ADR-0040 is checked at
registration; the ledger is a file reconciled with the scoreboard; a trial is
identified by its rule rather than its label; definitions are immutable files;
only what the engines execute is offered; and comparison names no winner. This
section says what each screen shows and in what order they are built.

### 11.1 The four screens

**Library** -- the Strategies screen as it is, plus two actions on each
version: *New draft from this* and *Compare with…*. Day and Retirement keep
saying why nothing serves them.

**Editor** -- one column, phone first. Each field shows the parent's value
beside the new one, and the `DRAFT → VALIDATED` gate runs on every change, with
its findings in words under the field they concern.

| field | offered today | why |
|---|---|---|
| mandate | swing only | the other two have no execution path (`UNSERVED_HORIZONS`) |
| entry | moving-average crossover: fast and slow windows | the one family the backtester runs from a definition |
| direction | long only, shown as not composable | the crossover rule enters long only (ADR-0041 decision 6, corrected 2026-12-04) |
| stop | percent below (or above, short) the entry | `stop_pct` |
| engine settings | shown, not editable | risk, sizing and the stop ladder are risk controls, which live outside a strategy's reach (`ROADMAP.md`); editing them is a later design |
| patterns, indicators, factor ranks, fundamentals | listed as **not composable yet** | the registries hold them; nothing runs them from a definition (§9 item 7) |

*Save* writes a new version at `DRAFT`, naming its parent and inheriting no
evidence. It does not commit. A draft identical to an existing version is not
saved twice; the screen opens the existing one.

**Compare** -- two versions as two columns (stacked on a phone): the
definition with differing fields marked, the stage and how it was reached, the
recorded findings with caveats, and the trials registered against each with
their verdicts. Results sit side by side only from registered trials over the
same window. No score, no ranking, no "better".

**Register a test** -- the one screen that can spend a trial:

1. *The cost, first.* "This would be trial 147. To count, its result must
   clear |t| > 2.6633, and registering it raises that bar for every later
   trial." Computed from the ledger file at the moment the screen opens.
2. *The new information* it rests on, chosen from the record's open lines --
   data the corpus does not hold, a different market, the short side. None of
   them: refused, with ADR-0040's sentence.
3. *The hypothesis*, one sentence, and what would show it wrong.
4. *The window and criteria*, read-only: the registration protocol's held-out
   window and the standing pass criteria.
5. *Register*: writes the pre-registration document and the ledger line. The
   screen then says what is left -- commit and push both -- and the run
   button stays refused until the registration is on `origin`.

**Results** (on the version's page) -- each registered trial with its number,
hypothesis, verdict, the hurdle it faced and the corpus limitations that travel
with every `research-01` result (`CLAUDE.md`). A failed trial is shown as fully
as a passed one and is never removable.

### 11.2 Build order

| slice | delivers | spends trials? |
|---|---|---|
| **1. Define and compare** | definition files (library moved, digests unchanged), editor, save as draft, compare, ledger file seeded at 146 with the scoreboard reconciliation test, the trial key over the rule, and the cost line of *Register a test* shown on every version | **No** -- nothing in it can run a result |
| **2. Register and run** | the registration screen, the pushed-registration check, runs in the background through the existing harness, results bound to the ledger line and assessed against the global count | Only when the owner registers one |
| **3. Compose more** | entry families beyond the crossover, each when the backtester can run it from a definition | No, by itself |

Slice 1 first because it is useful at once and cannot cost anything; slice 2
because its main gate (ADR-0040) would refuse almost every registration today,
so it has no user until new information arrives; slice 3 because every family
it adds needs engine work first.

### 11.3 What the design deliberately leaves out

* **Recording a promotion from the screen.** Promotions keep their citation
  rule and are recorded in code; a screen for them is a later design.
* **Editing engine settings.** Risk limits are portfolio controls, not
  strategy parameters, and must stay out of a strategy's reach.
* **Optimisation of any kind**: no sweep, no grid, no "try nearby values".
  That is the search ADR-0040 closed, and a builder that offered it would be
  the loophole §4 forbids.
* **The assistant registering trials.** It may draft a registration; the owner
  registers it.

### 11.4 Slice 1, built (2026-12-04)

**What exists.** `strategies/` holds every version as a file
(`tradeit.strategy.store`): the swing baseline's versions 1 and 2, pinned to
the library digest for digest. The Strategies screen lists each strategy's
versions newest first, with its stage, whether the nightly run uses it, and
whether it passes the first gate; each version can start a new draft or be
compared. The editor (`/strategies/new?from=<digest>`) offers the two windows
and the stop, checks the inputs and the first gate as you type, says whether
an identical version already exists, and saves a new file at Draft with the
author's reason; the engine settings and horizon are shown and fixed, and what
cannot be composed yet is listed. The comparison (`/strategies/compare`) marks
the differing fields, keeps each version's findings under it, and says that no
results can be set side by side until registered trials exist. Every strategy
shows the cost of testing from `docs/research/trials.jsonl`: trial 147, |t| >
2.6633.

**Where the dashboard may write.** Only `POST /strategies/check` (which saves
nothing) and `POST /strategies/drafts`, and only when started with
`--strategies` on loopback; a test on each side lists every write route and
fails on a new one. The front end's "the read side cannot write" invariant
was narrowed to those two paths rather than dropped.

**Found while building.** The design offered direction; the crossover rule
cannot enter short, so it is not offered (ADR-0041 corrections). The library
is pinned to the files rather than loaded from them, keeping the dashboard's
writes off the decision path. A trial's identity over the rule is
`rule_trial_key`, beside the unchanged `trial_key`.

**Slice 2 is held** (the owner, 2026-12-04: *"Yes, hold it"*). Registering and
running tests from the screen waits until new information arrives -- data the
corpus does not hold, a different market, or a new short-side rule -- because
until then ADR-0040 would refuse almost every registration it could make.
Nothing in slice 1 depends on it.
