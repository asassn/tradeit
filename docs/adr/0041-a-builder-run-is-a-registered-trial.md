# ADR-0041: A run from the builder is a registered trial, counted before it runs

**Status:** accepted
**Date:** 2026-12-04
**Approved by:** taken as an engineering decision under `CLAUDE.md`
(*"Decide it yourself"*), after the owner asked for the builder to be designed
on 2026-12-04. It reverses no written decision: it applies
[ADR-0040](0040-the-signal-search-is-answered.md) and the
`register-before-measuring` rule to a new surface, and tightens rather than
loosens either. Approving each trial stays the owner's, as it has been for all
146.
**Builds on** [`STRATEGY_BUILDER.md`](../STRATEGY_BUILDER.md) §4–§6, whose
§11 holds the screens and build order this ADR constrains.

## Context

The Strategies screen shows definitions; it cannot create, edit, compare or
test one. The builder is the screen that can. Its most dangerous button is the
one that measures a definition, because **a measurement is a trial**, and the
whole of the research record's protection against reporting the best of many
as the first of one is that every trial is counted (`overfitting.py`'s module
docstring). A builder that made measuring cheap would be a trial machine: the
edit-run-edit loop *is* a parameter search, and ADR-0040 closed the search
inside the frame it would mostly run in.

Three facts, measured 2026-12-04, shaped what follows:

1. **The global count lives in prose.** `SIGNAL_SCOREBOARD.md` §61 reads
   *"Ledger: 145 → 146 trials. Hurdle now |t| > 2.6610."* `TrialLedger` in
   code is in-memory and per hypothesis. Nothing a screen could read holds the
   146.
2. **A trial's identity in code cannot tell two rules apart.** `trial_key`
   hashes `BacktestSpec.strategy_config_digest`, and every script fills that
   with the *engine* settings' digest, which does not cover the entry rule
   (`tradeit.strategy.library`'s docstring says so). A 50/200 crossover and a
   20/100 crossover with the same engine settings share a key, so a builder
   counting through `trial_key` as it stands would count a parameter search as
   one trial. Harmless while trials are counted by hand; fatal for a screen.
3. **The hurdle rises about 0.002 a trial from here**: |t| > 2.6610 at 146,
   2.6633 at 147, 2.6701 at 150, 2.7655 at 200
   (`expected_max_of_normals`). Small per trial, which is why it must be shown
   per trial: a cost nobody sees is a cost nobody pays.

## Decision

### 1. Defining is free; measuring is a registered trial

Creating, editing, validating and comparing definitions reads no performance
data and spends nothing. **Any action that computes a result from prices for a
definition is a trial**, and the builder offers it only as *registering* one:
the hypothesis, the new information it rests on, the window and the pass
criteria are written down first, and the run refuses until they are. The pass
criteria are not fields on the form. They are the standing ones -- the hurdle
at the trial's number, and ADR-0034's half-the-edge rule out of sample -- shown
read-only, so a registration cannot choose a softer test for itself.

### 2. ADR-0040 is checked at registration

The form asks which open line the trial rests on, from the record's own list:
data the corpus does not hold, a different market, or the short side. With
none of them the registration is refused, quoting ADR-0040's sentence *"a
parameter not yet tried is not new information"*. **Today that means the
builder will refuse nearly every registration, and that is correct**: its value
now is defining, comparing and keeping the record, and its testing power
becomes useful when new information arrives.

### 3. The ledger is a file in the repository, reconciled with the scoreboard

The ledger becomes `docs/research/trials.jsonl`: append-only, one line per
trial, numbered. It opens with **one seed line** standing for trials 1–146 and
citing the scoreboard through §61. A test reads the scoreboard's last
*"Ledger: … → N"* and fails if it disagrees with the file's total, so neither
can move without the other -- the shape `test_documented_counts.py` already
applies to prose counts.

*Rejected: reconstructing 146 rows from the scoreboard.* Many trials were
recorded as batches (*"24 further trials, ledger 74 → 98"*) without their
specifications. Rows invented to fill them would carry identities nobody
recorded, which is fabricated provenance. One honest seed is better than 146
guessed rows.

*Rejected: a `research_trials` table in a database*, as `STRATEGY_BUILDER.md`
§9 item 2 anticipated. A file in a public repository has what a table on one
machine lacks: a timestamp nobody here controls once pushed, review in a diff,
CI that can read it, and one home with the pre-registrations, ADRs and
scoreboard it is reconciled against. `register-before-measuring` already
means *push the criteria before reading the window*; the ledger line joins the
pre-registration in the same pushed commit.

### 4. A trial is identified by the rule, not the label

The builder keys a trial on the definition's digest **with its name removed**,
plus the specification's window, universe, capital, cost and fill models.
Renaming a definition is not a new experiment; changing a parameter always is.
`trial_key` itself is not changed: the scripts' existing keys stay
reproducible, and the builder adds the definition to the key rather than
redefining the old one.

### 5. Definitions are files, and a version is never edited

A definition is a JSON file under `strategies/`, named by strategy, version
and digest. Saving an edit writes a **new** file at `DRAFT`, naming its
parent's digest and inheriting no evidence (`STRATEGY_BUILDER.md` §5). A test
recomputes every file's digest from its content and fails if one was edited in
place. The library's two swing versions become the first two files, and their
digests must come out unchanged -- measured, not assumed, when the move is
made.

The dashboard becomes a writer for the first time, and **only of these two
things**: draft definition files, and registrations. It never writes the
decision record, the paper book, the corpus or the capture. It never commits
or pushes; a person does, and a run refuses until its registration is on
`origin`. It binds to loopback only, as it already does.

*Rejected: keeping definitions in code.* `tradeit.strategy.library` chose code
on 2026-11-28 because nothing created definitions without code, and said the
choice ended when the builder arrived. This is that point.

> **Correction, 2026-12-04, found while building slice 1.** The library's
> versions *are* files in the store, but **the library is not loaded from
> them**: the nightly run still builds from `tradeit.strategy.library`, and
> `tests/unit/test_strategy_store.py` pins every library version to its file,
> digest for digest. Loading the library from the files would have put a
> directory the dashboard writes on the decision path, so a saved draft could
> change what trades without anyone deciding it in code. A draft reaches
> trading only by being written into the library, on purpose.

### 6. Only what the engines execute is offered

The editor offers the choices a definition can actually be run with, and no
others. Today that is one entry family -- the moving-average crossover, with
its two windows -- plus direction, stop and mandate. Patterns, indicators,
factor ranks and fundamental filters exist in registries but **cannot be
executed from a definition yet** (§9 item 7); the editor lists them as not
composable rather than offering options that would silently do nothing. Each
joins the editor when the backtester can run it from a definition, not before.

A short definition is expressible because the short side is built
(`SHORT_SIDE_DESIGN.md`). Direction is written into the digest only when it is
short, so the two existing long versions keep their digests.

> **Correction, 2026-12-04, found while building slice 1.** The crossover rule
> (`MovingAverageCross`) enters long only; the short side is built in the
> sizer, the book and the backtester, but no rule proposes a short from a
> definition. So by this decision's own test, direction is **not offered**,
> and the editor lists "going short with this rule" as not composable yet.
> It joins the editor when a rule can enter short from a definition.

### 7. Comparison shows evidence side by side and names no winner

Two versions are compared on their definitions (what differs, highlighted),
their stages, their recorded evidence with its caveats, and the trials
registered against them. Results sit side by side only when both come from
registered trials over the same window; otherwise the screen says they are not
comparable. There is no combined score and no ranking of versions
(`STRATEGY_BUILDER.md` §6, ADR-0025).

## Consequences

* The first slice can be built and used without spending a trial, because it
  cannot spend one.
* The scoreboard keeps its narrative; the ledger file becomes the count. Every
  trial from now on, from a script or from the screen, is a line in the file.
  Scripts are not changed to write it: they never registered trials
  themselves, people did, and the reconciliation test makes forgetting the
  file fail CI.
* A registration can be made from a phone. A run cannot start until the
  registration is pushed, which needs the Mac. That is friction on purpose:
  the push is the registration's timestamp.

## What this does not decide

* **No threshold, criterion, window or strategy parameter changes.** The pass
  criteria a registration shows are the ones already standing.
* **It does not reopen the search.** ADR-0040 stands, and decision 2 enforces
  it.
* **It does not let the assistant register trials.** Approving a trial stays
  with the owner, in chat or on the screen.
* **No promotion is recorded from the screen** in any slice designed here.
  Promotion keeps its citation rule, and recording one from the screen is a
  later design.
