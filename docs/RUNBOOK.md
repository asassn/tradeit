# Runbook — what to do when something is wrong

Phase 12 asks for operational runbooks. This is the first one, and it is
deliberately short: a runbook nobody reads is as useless as a monitor nobody
runs, and most of what a long one would contain belongs in the code that
enforces it instead.

**Start here, always:**

```
PYTHONPATH=src .venv/bin/python -m tradeit.cli status --db sqlite:///research01.sqlite
```

It computes nothing, finishes in about two seconds, and names the database it
read. **Check that name first** — the configured DSN and the `research-01`
corpus are different databases, and the commonest confusion in this project is
reading one while meaning the other.

---

## "Trading has stopped and I do not know why"

Three things stop trading, they are enforced in different places, and the
distinction matters because they need different responses.

### 1. The portfolio is halted on a reconciliation discrepancy

**What it means:** our model of the book disagrees with the broker's. Every
decision taken afterwards would be computed from a book that does not exist.

**How to tell:** `BrokerExecutionService.is_halted(portfolio_id)` is True, and
`halt_reason(portfolio_id)` lists typed `Discrepancy` values — kind, instrument,
both views. A `DISCREPANCY` entry is in `journal_entries` with the same detail.

**What to do:** read the discrepancies. `magnitude` is `None` when one side has
no value at all, which means a position exists on one side only — a different
problem from a quantity that drifted. **The broker is authoritative.** Correct
our state to match, never the reverse.

**To resume:** `service.resume(portfolio_id, session_date=…, resolved_by=…,
note=…)`. Both the name and the note are required, and the halt **will not
clear itself** — a later reconcile that happens to agree leaves it standing,
because a disagreement that resolves itself is where silence is most dangerous.

### 2. The kill switch is thrown

**What it means:** order placement is stopped, either by the system detecting
its own problem or by an operator.

**How to tell:** `KillSwitch.engaged_reason` carries the reason. Orders raise
`OrderRefusedByControl`, and each refusal is journalled as `DECLINED`.

**What to do:** if it was thrown **by file**, a process cannot clear it —
deliberately, because that one is the operator's and clearing it would overrule
the person who threw it. Delete the file yourself once the cause is understood.
If it was thrown in-process, `disengage(cleared_by=…, note=…)` requires both.

**An unreadable switch file counts as thrown.** That is not a bug: a control
that stopped working when the filesystem was in trouble would be worthless
exactly when it was needed.

### 3. A pre-trade control refused the order

**What it means:** the order was wrong, or the data behind it was.

**How to tell:** `OrderRefusedByControl.refusals`, each with its kind.
`STALE_DATA` means the instrument's data is older than the configured
tolerance — or has never been seen, which is the most stale a thing can be.
`DUPLICATE_ORDER` means this trade was already sent, possibly **under a
different id**, which is the case a venue's idempotency key cannot catch.

**What to do:** stale data is an ingestion problem, not a trading one. A
duplicate is a decision problem: something decided twice, and the second
decision is the one to investigate.

---

## "Is this strategy ready?"

```
.venv/bin/python scripts/readiness_report.py
```

It reports `PROMOTE` or `HOLD` per rung with every criterion's verdict. Read the
verdicts, not the headline:

* **`FAIL`** — measured, and not good enough. Needs better evidence.
* **`UNRESOLVED` / "not measured"** — nobody ran the test. Needs a run.
* **`UNRESOLVED` / "threshold not approved"** — needs a **decision**, and no
  amount of further work will supply it. Four criteria are in this state by
  design.

**`HOLD` is the current correct answer** for everything this project has built.
There is no validated out-of-sample edge after 144 ledger trials.

---

## "Has a running strategy decayed?"

`readiness.decay.assess_decay(expectation, live_returns)`.

**Read `minimum_detectable_shortfall` before the verdict.** Below thirty live
trades there is no verdict at all, and above it a `CONSISTENT` verdict whose
detectable floor exceeds the whole expected edge is *compatible with the edge
having disappeared* — the assessment says so in words. A green light with a
large floor is not evidence the strategy is working.

**`OUTPERFORMING` deserves the same attention as underperformance.** Beating a
backtest by more than sampling noise usually means the backtest was wrong.

---

## "Is the forward capture still running?"

**This is the question a scheduled job actually fails at.** It does not crash
loudly; it stops, and the record simply ceases to grow.

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli status \
  --db sqlite:////Users/ericsasson/Documents/TradeItData/out/forward.sqlite \
  --as-of $(date -u +%Y-%m-%d)
```

Read **"most recent ask"** and its age. A few days is a sleeping laptop, which
the 7-session trailing window recovers on its own. A week or more means the job
is not running.

Check the agent and its own logs:

```bash
launchctl list | grep tradeit
tail -20 /Users/ericsasson/Documents/TradeItData/out/forward_capture.err
```

`launchctl list` prints the last exit status. A non-zero code there with an
empty record means the job fired and failed before writing anything — the
`.err` file is where that lands.

**A rate-limit refusal and a market silence are different rows and must not be
confused.** A refusal is a fact about the vendor; a silence — `rows_returned =
0` with status `empty` — is a fact about the security, and it is what a
delisting is made of. The free Tiingo allowance is roughly 50 unique symbols a
day, which is why the universe is 48 and why a manual run during the day can
starve the scheduled one.

To reinstall or stop it:

```bash
launchctl bootout gui/$(id -u)/com.tradeit.forward-capture
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tradeit.forward-capture.plist
```

---

## "What have the companies announced?"

Since 2026-12-16 the nightly job ends by asking the SEC what each of the 195
watched companies has reported on Form 8-K (a foreign company uses 6-K), and
keeps what is new in the forward record. Today shows the past week for the
stocks a portfolio holds or is about to buy; a stock's page shows everything
recorded, about a year. **Nothing that trades reads it.**

To ask now, or to see who would be asked without asking:

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli forward announcements \
  --universe ops/forward_universe.txt --universe ops/forward_universe_eodhd.txt --dry-run
```

Drop `--dry-run` to ask. It takes about 45 seconds, keeps to half the SEC's
published request limit, and adds nothing on a second run. It sends each
company's SEC number and `EDGAR_USER_AGENT`, and nothing else; without that
variable in the environment it does not ask. The nightly job reads it from
`.env`; do not `source` that file, whose values are not shell.

**"The SEC lists ACH as ACCH"** in the log is a company that changed its ticker
*or left its exchange*, and only its filings say which. Read them before doing
anything. ACH was the second: delisted by the NYSE and trading over the counter
since 17 November 2026 (8-K, item 3.01). Recording that as a rename would join
two markets into one price series, which is the ELME break over again
([`ELME_VENUE_BREAK_2026-11-15.md`](ELME_VENUE_BREAK_2026-11-15.md)). A true
rename goes in `docs/research/ticker_changes.json`, with the owner's approval.

---

## "How does this stock compare with its industry?"

The stock page's **Industry** tab places a stock among the companies that share
its SEC industry code, and Today groups each portfolio's holdings by broad
sector with each company's industry beneath. Neither draws a verdict.

The tab reads a table prepared once per corpus load, because one company's
valuation takes up to a second to compute and an industry can hold hundreds.
**After loading new prices or fundamentals into the corpus, prepare it again**,
summary first, since the second reads the first:

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus build-summary --corpus research01.sqlite
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus build-industry --corpus research01.sqlite
```

The second took 17 minutes over 5,749 stocks on 2026-12-21. Until it is
run the tab says so, and after a load it keeps showing the previous date, which
it prints: **the comparison is as old as the date on it**, not as old as
tonight's prices. The industry names come from the SEC's published code list,
kept in `src/tradeit/edgar/sic_titles.py`; nothing is fetched to show them.

---

## "Why does a company show a name I don't recognise?"

Stock pages, search and the Industry tab show the name a company traded under:
today's for one that still trades, the one before its last trading day for one
that stopped. Where the corpus recorded a different name, the stock page shows
it underneath as "Earlier filed as …", and search finds a company by any name
it ever filed under. Names are the SEC's index entries, letter for letter, so
many are in capitals.

The names come from the EDGAR full-index on this Mac, which the nightly run
keeps current, but they are read into the corpus only when this is run (about
10 minutes; nothing is fetched):

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus build-names --corpus research01.sqlite
```

A company renamed since it was last run keeps its previous name until the next
run. Without the table, every page falls back to the name the corpus recorded.

---

## "Why is a company's market value blank?"

The Valuation and Industry tabs leave out market value, price to earnings,
price to book and cash flow yield for a company whose share count cannot be
confirmed to count the shares that trade here, and say why in one sentence at
the top. That is any company that files as a foreign company (Form 20-F or
40-F), is incorporated outside the US, or has no SEC filing summary saying
where it is incorporated. Many such companies trade here as depositary
receipts, each standing for several of their own shares, and their filed share
count made Akari Therapeutics look like a $1 trillion company. Some of the
withheld figures would have been right; nothing on this Mac tells them apart.

Most such companies are settled by the cover page of their latest annual
report, which lists the class that trades under each symbol and, for
depositary shares, how many of the company's own shares each stands for. Those
covers are fetched from the SEC once (about 1,450 requests, under seven
minutes; it needs `EDGAR_USER_AGENT` and can be rerun, asking only for what is
missing) and kept as evidence under `TradeItData/edgar/covers`:

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus fetch-covers --corpus research01.sqlite
```

The record is then read from the SEC financial statement data sets and those
covers, both on this Mac (about 15 seconds), and the Industry tab's table must
be rebuilt after it:

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus build-domicile --corpus research01.sqlite
```

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli corpus build-industry --corpus research01.sqlite
```

Without the record, every company's share-based figures are withheld rather
than computed. A stock that split after the share count it last filed has them
withheld too, with the split named, until a filing counts the new shares.

---

## "Why did I get a notification, or not get one?"

Since 2026-12-16 the nightly job ends by notifying the owner's phone
([ADR-0043](adr/0043-the-phone-is-notified-by-tradeit-itself.md)). Turn it on or
off **on the phone**: TradeIt, System, Notifications. Every one sent is there in
full, and tapping one opens it there. It needs the
`https` address below. Turning it on sends one at once.

| | |
|---|---|
| One, most trading nights | how each portfolio moved, its trades, news from companies it holds |
| "Something went wrong with TradeIt" | the job ran and part of it failed; the log says which |
| None, weekend or holiday | normal: nothing has happened since the last one |
| **None after a trading day** | the Mac was off or asleep, or the push service refused; read the log |

To see what it would say, sending nothing:

```bash
.venv/bin/python ops/forward_daily.py --notify-only --dry-run
```

Without `--dry-run` it sends. What was told last is in
`~/Documents/TradeItData/out/nightly_notification.json`, written only once a push
service has accepted one, so a night that could not be told is told in the next.

`phone_notifications.json`, beside it, holds this Mac's signing key and each
browser's address. **Never commit, print or copy it**: an address is all anybody
needs to be a step from writing to that phone. Deleting it turns every phone off,
and each must then be turned on again.

---

## "What should each portfolio do today?"

The question the system is for, and the screen it opens on:

```bash
.venv/bin/pip install -e ".[api]"
PYTHONPATH=src .venv/bin/python -m tradeit.cli dashboard \
  --record ~/Documents/TradeItData/out/decision_record_2003_2019_trail_2026-12-05.sqlite \
  --walkforward ~/Documents/TradeItData/out/robustness_record_trail_2026-12-05.sqlite \
  --corpus research01.sqlite \
  --forward ~/Documents/TradeItData/out/forward.sqlite \
  --paper ~/Documents/TradeItData/out/paper_swing.sqlite \
  --paper ~/Documents/TradeItData/out/paper_retirement_ladder.sqlite \
  --paper ~/Documents/TradeItData/out/paper_retirement_hold.sqlite \
  --declaration docs/examples/portfolios.example.json
```

The three `--paper` files are the practice portfolios the nightly run keeps. The
first must be the swing book; without the other two, every screen says no
Retirement portfolio is attached.

The record is the re-run of 2026-12-06 with the **trailing stop working**
([`TRAILING_STOP_RERUN_2026-12-06.md`](TRAILING_STOP_RERUN_2026-12-06.md));
until then no backtest's stop ever trailed. The split-fixed record of
2026-11-29 and the original `decision_record_2003_2019.sqlite` are kept beside
it, unchanged; the original was computed with a crossover copy that read stock
splits as falls ([`SPLIT_FIX_RERUN_2026-11-29.md`](SPLIT_FIX_RERUN_2026-11-29.md)).

Then open <http://127.0.0.1:8000/>. The screen is served from that same
process, so it needs no network at all.

Per horizon, side by side and never merged: what is held, what it would buy or
sell with the constraint that sized it, and **what it refused and by which
limit** — for example `TXN  sector limit reached  heat limit exceeded — would
have ranked 1`. The refusals are what make the rest checkable: a page showing
only what a system would buy looks identical whether its limits are working or
absent ([ADR-0039](adr/0039-a-refusal-must-name-the-limit-that-caused-it.md)).

Without `--declaration` the plan says so rather than showing an empty
portfolio. Without `--corpus` likewise: a plan is made against prices, and the
record holds none.

**`--declaration` is a file you write, and that is deliberate.** Nothing in
this repository writes a `portfolios` or `positions` row, so there is nothing
to read holdings from; reading from the empty tables would produce a confident
plan for an empty portfolio, which is indistinguishable from a portfolio that
genuinely holds nothing. Copy
[`examples/portfolios.example.json`](examples/portfolios.example.json) and
edit it. Nothing in it has a default, including each holding's stop and its
session count — a defaulted stop invents the position's size, because
risk-based sizing derives shares from the entry-to-stop distance, and a
defaulted session count suppresses the time stop that should close it. It is
read at startup, so a missing field is reported before the server binds rather
than when somebody opens the page.

The same plan runs on the command line, for one horizon or for the whole file:

```bash
PYTHONPATH=src .venv/bin/python -m tradeit.cli plan --declaration docs/examples/portfolios.example.json
```

**Day declines to be scored**, and says why: its primary corpus is
`intraday-01`, which does not exist
([ADR-0030](adr/0030-day-is-deferred-not-deleted.md)). Daily bars are in Day's
eligible set, so a Daily slate would be admissible and would look plausible —
but its setup and trigger layers would both be absent, and the result would be
a swing plan wearing a day-trading label.

**"Not armed" is not a warning you can clear.** It lists controls that exist in
this system and cannot fire as currently wired, measured from the cycle rather
than written down. Four risk rules are never installed, the trailing stop
engages only on an ATR nothing supplies, and `insufficient_cash` is unreachable
by construction. Installing the four changes what a backtest measures, so it
needs an explicit scoped proposition before it happens.

**Nothing on this screen may be acted on as a recommendation.** No signal here
has a validated portfolio edge — the best measured one passes an out-of-sample
test as a signal and lost to a random portfolio in four of four samples as a
portfolio — and every plan carries that statement beside its numbers.

## "Open TradeIt on the phone"

Approved by the owner 2026-12-15. A second, **view-only** copy of the dashboard
runs on this Mac all the time, and Tailscale, a private link between the
owner's own devices, passes it to the phone. Nothing is published, and the Mac
must be on, online and logged in.

Install the copy. It starts at once, at every login, and again if it stops:

```bash
cp ops/com.tradeit.phone-dashboard.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tradeit.phone-dashboard.plist
```

Then, with Tailscale switched on, connect it. Tailscale refuses this while it
is off, and remembers it afterwards:

```bash
tailscale serve --bg --https=443 8715
```

The first time, it prints a link to switch on HTTPS certificates for the owner's
Tailscale account. `--http=80` in its place works for reading, but a browser
allows no notifications there.

`tailscale serve status` prints the address. On the phone, install Tailscale,
sign in with the same account and open it.

**Turn phone access off**, and leave everything else as it was:

```bash
tailscale serve --https=443 off
```

Remove the background copy as well:

```bash
launchctl bootout gui/$(id -u)/com.tradeit.phone-dashboard
rm ~/Library/LaunchAgents/com.tradeit.phone-dashboard.plist
```

**Restart it after changing the dashboard's code.** The screens are read from
disk but the Python behind them is loaded once, so a copy left running serves
new screens over old answers:

```bash
launchctl kickstart -k gui/$(id -u)/com.tradeit.phone-dashboard
```

If the phone shows nothing, check in this order: the Mac is awake and logged
in, Tailscale is on at both ends, and then the copy itself, whose errors are in
`~/Documents/TradeItData/out/phone_dashboard.err`. It exits at once if a file
it was given has moved, so a re-run that renames the decision record means
editing the plist.

What was decided, and what was not:

- **The copy still binds to this Mac only.** Opening it to the home network
  would show a page with no password to everyone on the Wi-Fi, and would not
  work away from home. Renting a server costs money and moves the data.
- **It is started without `--strategies`, and must stay that way.** The
  dashboard allows a draft to be saved when it is bound to this Mac, and
  through Tailscale every request arrives from this Mac. So for this copy the
  bind address proves nothing about who is asking, and leaving the store out is
  the only thing keeping a phone from writing
  ([ADR-0041](adr/0041-a-builder-run-is-a-registered-trial.md)). A test holds
  it. **Never point Tailscale at a copy that has a store.**
- **`https`, since 2026-12-16.** Until then it was plain `http`, because
  Tailscale encrypts the link itself and its `https` puts this Mac's Tailscale
  name in a public certificate list. Notifications need `https`, and the owner
  accepted the listing for them. The name is public; the page is still reachable
  only from the owner's own devices.
- **A phone may write one thing here:** whether it wants the nightly
  notification. That reaches no record, portfolio or strategy.
- **Never `tailscale funnel`.** That one is public.

## "Why did it do that?"

The decision record answers it, and the same service serves it.

**This block used to read
`uvicorn --factory "tradeit.api:create_app"` and could not work.** `create_app`
takes the record's DSN and has **no default** — deliberately, because the
record and the corpus are different databases and a service that defaulted to
the configured DSN would read whichever happened to be configured — and the
wrapper this page said was needed to pass one had never been written, so the
command raised `TypeError` before binding a port. `tradeit dashboard` is that
wrapper ([ADR-0035](adr/0035-the-dashboard-shows-what-the-record-holds.md)).

`--record` is required for the same reason, and **a path that does not exist
is refused rather than created**: SQLite makes an empty database on connect, so
a mistyped path would otherwise start a service that answers every route with
nothing — which reads exactly like a record in which nothing happened.

The dashboard serves a **React bundle** that is committed under
`src/tradeit/api/static/`, so `pip install` alone is enough to run it — an
operator never needs Node. To *change* the front end:

```bash
cd web && npm ci && npm run dev
```

That runs Vite on :5173 with hot reload, proxying data to the Python service
on :8000, so start the dashboard too. `npm run build` writes the bundle back
into the package; commit it with the source change
([ADR-0037](adr/0037-the-interface-is-designed-before-its-pages.md)).

If no bundle is present, the hand-written fallback page is served instead, so
a fresh checkout is never a 404.

`--forward ~/Documents/TradeItData/out/forward.sqlite` adds the capture-health
view — the nightly agent's liveness, which is otherwise visible only through
`tradeit status`. It reads an **age**, not a count: a stopped agent does not
crash, it just stops writing.

`--corpus` is optional and enables the valuation panel only. It is a
**different database** from the record: the record holds what the system
decided, the corpus holds what the world did, and they have separate id
spaces. Without it `/securities/{id}/valuation` answers `501` rather than
returning an empty panel, which would read as a claim about the company.

`--host` defaults to loopback and warns when it is changed. The service is
read-only and cannot trade, but nothing authenticates it.

Fill the record first, or every answer is empty:

```bash
.venv/bin/python scripts/record_decisions.py --tickers AAPL,MSFT,IBM
```

**Read `missing` before anything else.** `GET /sessions/{date}` returns the
links that hold no rows, and that field is the difference between *nothing
happened* and *nobody wrote it down*. A session with empty lists and no
`missing` was quiet; one with empty lists **and** `missing` was not recorded.

A decision session showing orders and **no executions is correct** — the engine
settles yesterday's decisions against today's prices, so the execution belongs
to the next session.

**The service has no trading authority, and cannot write to any database.** A
test asserts that, and the request session is rolled back on the way out so a
route that accidentally wrote could not persist it. The one thing it can write
is a strategy draft, as a file, and only when started with `--strategies`.

**There is no buy/sell verdict and will not be one.** `GET
/instruments/{id}/scores` returns the scores as recorded and computes nothing
across them: a single number across horizons is what the three-horizon
architecture exists to prevent.

---

## "Can this place a real trade?"

**No, and not by accident.** `trading_mode=live` requires a machine-local
authorisation file that does not exist; `Settings` refuses to construct without
it, so live mode cannot even be configured. `PaperBroker` additionally refuses
to be constructed where orders are not simulated, checking for itself rather
than trusting its caller.

`tradeit status` reports the interlock state. **Completing every roadmap phase
does not authorise live trading** — that is the owner's decision and a separate
act.

---

## What this runbook does not cover

**Incident response for a live system, because there is no live system.**
Writing a procedure for an incident class that cannot yet occur would produce a
document that is wrong by the time it is needed. It is owed when the first
strategy reaches `LIMITED_LIVE`, and not before.
