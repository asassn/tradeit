#!/usr/bin/env python
"""A paper session where the venue is the book, not a replay of one.

The equivalence run of 2026-10-18 replayed the backtester's own orders through
the venue and found 1,457 of 1,457 fills identical. That proves the two produce
the same fill for the same order, and it **cannot** find a defect in the loop:
in what we believe we hold, in what we therefore decide next, or in whether a
drift is ever noticed. A replay has no loop -- the decisions were already made.

This runs :class:`~tradeit.execution.live_shape.LiveShapedSession`, where the
broker owns the book, our state is an independent model updated only from
reported fills, and reconciliation runs every session before anything is
decided.

What a disagreement would mean here
-----------------------------------

In the replay, a disagreement meant the venue's arithmetic differed from the
backtester's. Here it means **our model of the book has drifted from the
broker's**, which is the failure the halt exists for and the one a backtest
structurally cannot have, because there the book and the venue are the same
object.

So the measurement is: how many sessions reconcile clean, and if any do not,
what drifted and when. A run that halts early is not a failed run -- it is the
halt working, and the drift is the finding.

Stopping and resuming
---------------------

With ``--record`` the book is written down at the close of every session --
`positions` kept current, one `portfolio_snapshots` row and one
`risk_snapshots` row per session, committed each time so the process can die
at any point. With ``--resume`` the next run continues that book instead of
starting flat, which is what makes a paper run a *run* rather than a series of
unrelated days.

Two things are re-derived rather than resumed, and the distinction is the whole
design:

* **The stop ladder is not re-derivable**, so it is stored. A high since entry
  needs every bar of the holding period replayed, and a trailing stop resumed
  from a reset high is looser than the one that was in force. A position whose
  high was never recorded is **refused**, not defaulted.
* **Orders in flight are stored and restored** (2026-11-26). Every order is
  decided at a close and fills at the next session's bars, so each one is in
  flight when its process ends. Before they were recorded, a book run one
  process per session placed 379 orders over 144 sessions and filled none.
  Each order's protective stop is stored with it; its reference bar, which sets
  the fill price, is re-derived from the corpus.
* **The signal's own state is re-derivable**, so it is not stored. The moving
  averages are a function of prices alone, and a resumed run walks the sessions
  it has already recorded through the candidate source without deciding on
  them -- otherwise the first session back would see a crossing that never
  happened.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")

from backtest_research01 import _universe
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.backtesting.baselines import base_rules
from tradeit.backtesting.corpus import CorpusSessionData
from tradeit.config import Settings, TradingMode
from tradeit.decide import armed_rules, resolve_universe
from tradeit.execution.live_shape import LadderState, LiveShapedSession
from tradeit.execution.paper import OrderInFlight, PaperBroker
from tradeit.execution.service import BrokerExecutionService
from tradeit.execution.simulation import BarFillModel, ParticipationCostModel
from tradeit.forward.paper_data import SplicedSessionData
from tradeit.forward.renames import admitted_renames, load_changes
from tradeit.observability.portfolio_record import (
    last_recorded_session,
    load_ladder_state,
    load_open_orders,
    load_portfolio_state,
    portfolio_named,
    record_borrow,
    record_decision,
    record_portfolio,
    record_portfolio_snapshot,
    record_risk_snapshot,
    record_rule_observations,
    recorded_peak_equity,
    sync_executions,
    sync_orders,
    sync_positions,
)
from tradeit.opportunity.screen import observe_crossover
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.base import PortfolioState
from tradeit.portfolio.cycle import PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopLadder
from tradeit.risk.contextual import SectorExposureRule
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.risk.rules import (
    GrossExposureRule,
    MaxPositionsRule,
    PortfolioHeatRule,
    PositionSizeRule,
)
from tradeit.risk.snapshot import build_snapshot
from tradeit.storage.session import install_sqlite_busy_timeout
from tradeit.storage.sqlite_record import add_missing_nullable_columns
from tradeit.storage.tables import Base
from tradeit.strategy.library import SWING_BASELINE
from tradeit.strategy.retirement import RetirementArm, engine_config, selector

#: Which book a run drives. ``swing`` is the nightly book since 2026-11-28;
#: the two Retirement books (``docs/prereg/RETIREMENT_PAPER_2026-12-12.md``)
#: share one set of random picks and differ only in the stop ladder.
STRATEGIES = ("swing", "retirement-ladder", "retirement-hold")


def _read_only(path: str) -> Session:
    """A capture record, opened so that nothing here can write to it."""
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        # Checked first: SQLite creates an empty file on connect, and an empty
        # record would read as a market in which nothing traded.
        raise SystemExit(f"no record at {resolved}")
    return sessionmaker(
        bind=create_engine(f"sqlite:///file:{resolved}?mode=ro&uri=true", future=True),
        future=True,
    )()


def _latest_session(record: Session) -> dt.date:
    latest = record.execute(text("select max(session_date) from ohlcv_bars")).scalar_one()
    if latest is None:
        raise SystemExit("the forward record holds no bars, so there is no latest session")
    return dt.date.fromisoformat(str(latest)[:10])


#: The paper venue's account. Its broker ids are ``<account>-<sequence>``, and
#: `sync_executions` rebuilds them from a fill's sequence to find the order.
ACCOUNT_ID = "live-shape"

SECTORS_AS_OF = text("""
    SELECT instrument_id, sector FROM sectors
    WHERE scheme = 'SIC' AND valid_from <= :as_of
      AND (valid_to IS NULL OR valid_to > :as_of)
""")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite:///research01.sqlite")
    ap.add_argument("--tickers", required=True)
    ap.add_argument("--start", default="2010-01-04")
    ap.add_argument("--end", default="2019-12-31")
    ap.add_argument("--capital", type=Decimal, default=Decimal(100000))
    ap.add_argument(
        "--record",
        default=None,
        help=(
            "sqlite file the BOOK is written to, separate from --db, which stays "
            "read-only. Omit to run without persisting, as every run before "
            "2026-11-24 did."
        ),
    )
    ap.add_argument(
        "--name",
        default="live-shape-paper",
        help="portfolio name within the record; how a run says which book it is",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="continue the recorded book rather than starting flat",
    )
    ap.add_argument(
        "--forward",
        action="append",
        default=[],
        metavar="RECORD",
        help=(
            "a capture record to continue the corpus with, read only; repeatable, "
            "backfill first and the forward record last. Bars after the corpus ends "
            "come from these, spliced by tradeit.forward.paper_data"
        ),
    )
    ap.add_argument(
        "--decide-from",
        default=None,
        help=(
            "first session a fresh book decides on; earlier sessions only warm the "
            "signal. A forward paper book decides from a session nobody had seen when "
            "it was set up"
        ),
    )
    ap.add_argument(
        "--strategy",
        choices=STRATEGIES,
        default="swing",
        help="which book: the swing baseline, or one of the two Retirement books",
    )
    args = ap.parse_args()
    if args.strategy != "swing" and not args.decide_from:
        # The Retirement grid counts from the first decision session, so a run
        # without one has no rebalance dates -- it would hold cash for ever.
        ap.error("a Retirement book needs --decide-from: its rebalances count from it")
    if args.resume and not args.record:
        ap.error("--resume needs --record: there is nothing to resume from without one")

    tickers = tuple(t.strip().upper() for t in args.tickers.split(",") if t.strip())
    session: Session = sessionmaker(
        bind=install_sqlite_busy_timeout(create_engine(args.db, future=True)), future=True
    )()
    forwards: tuple[Session, ...] = tuple(_read_only(path) for path in args.forward)
    start = dt.date.fromisoformat(args.start)
    # `--end latest` is the last session the forward record holds, which is
    # what a nightly job wants: decide on whatever tonight's capture brought.
    end = (
        _latest_session(forwards[-1])
        if args.end == "latest" and forwards
        else dt.date.fromisoformat(args.end)
    )
    decide_from = dt.date.fromisoformat(args.decide_from) if args.decide_from else None
    if forwards:
        # **Per date, refusing ambiguity**, not `_universe`'s earliest alias --
        # the rule `tradeit.decide.resolve_universe` documents, after the
        # earliest-alias rule resolved DIS to a security with no prices in the
        # window. A forward book trades today's holder of a ticker.
        # Renames after the corpus ends, from the registrant's own filing
        # (`tradeit.forward.renames`): CASK is the security the corpus knows as
        # MGPI. A refused rename is reported and its ticker left unresolved.
        renames, refused_renames = admitted_renames(session, load_changes())
        for change, why in sorted(refused_renames.items()):
            print(f"  rename refused: {change} ({why})")
        resolved, why_not = resolve_universe(session, tickers, end, extra=renames)
        for ticker, why in sorted(why_not.items()):
            print(f"  not resolved: {ticker} ({why})")
    else:
        resolved = _universe(session, tickers)
    # **From the one definition** (`tradeit.strategy.library`), which the
    # Opportunities and Strategies screens read too. Until 2026-11-28 the
    # windows and the stop were literals here and restated on the screen.
    strategy = SWING_BASELINE
    arm = None if args.strategy == "swing" else RetirementArm(args.strategy.split("-")[1])
    config = strategy.engine_config() if arm is None else engine_config(arm)
    universe_ids = set(resolved.values())
    rows = session.execute(SECTORS_AS_OF, {"as_of": start.isoformat()}).all()
    sectors = {int(i): str(s) for i, s in rows if int(i) in universe_ids}
    print(f"universe: {len(resolved)} of {len(tickers)} resolved, {len(sectors)} classified")

    # The swing rule is built here whatever the book: the Opportunities rows
    # are its observations, and only the swing book writes them (below).
    rule = strategy.rule()
    source = rule if arm is None else (lambda day, bars: [])
    data: CorpusSessionData | SplicedSessionData
    if forwards:
        data = SplicedSessionData(
            corpus=session,
            records=forwards,
            universe=tuple(sorted(resolved.values())),
            start=start,
            end=end,
            candidate_source=source,
        )
        print(
            f"spliced : corpus to {data.corpus_end}, records to {data.last_session}; "
            f"{len(data.refused)} refused"
        )
        symbols = {v: k for k, v in resolved.items()}
        for instrument_id, why in sorted(data.refused.items()):
            print(f"  refused: {symbols.get(instrument_id, instrument_id)} ({why})")
    else:
        data = CorpusSessionData(
            session=session,
            universe=tuple(sorted(resolved.values())),
            start=start,
            end=end,
            candidate_source=source,
        )
    rule.splits_on = data.splits_on
    if arm is not None:
        # Built after the data, whose split dates it reads, then installed as
        # its candidate source -- the order `backtest_stop_ladder.py` uses.
        assert decide_from is not None
        data.candidate_source = selector(decide_from, data.splits_on)
        print(f"book   : Retirement, {arm.value} arm, picks every 63 sessions from {decide_from}")

    record: Session | None = None
    portfolio_id = 1
    peak: Decimal | None = None
    resume_from: PortfolioState | None = None
    ladder: dict[int, LadderState] = {}
    resume_after: dt.date | None = None
    in_flight: tuple[OrderInFlight, ...] = ()
    pending_stops: dict[int, Decimal] = {}
    if args.record:
        # `create_all` rather than a migration, matching `record_decisions.py`:
        # this is a scratch record an operator names, not the project database.
        # The three ladder columns are on the ORM and in migration 0022, so the
        # two agree.
        record_engine = install_sqlite_busy_timeout(
            create_engine(f"sqlite:///{args.record}", future=True)
        )
        Base.metadata.create_all(record_engine)
        # `create_all` never adds a column to a table that exists, so a book
        # made before a column was added would fail on the first query naming
        # it. Nullable columns only; anything else is refused.
        for added in add_missing_nullable_columns(record_engine, Base.metadata):
            print(f"record : added column {added}")
        record = sessionmaker(bind=record_engine, future=True)()
        row = portfolio_named(record, args.name)
        if row is None:
            row = record_portfolio(
                record,
                name=args.name,
                mode=TradingMode.PAPER,
                initial_capital=args.capital,
                inception_date=decide_from or start,
                broker_account_ref="live-shape",
                strategy_id=None,
            )
            record.commit()
            print(f"record : {args.record} (portfolio {row.id} created, name {args.name!r})")
        else:
            print(f"record : {args.record} (portfolio {row.id} continued, name {args.name!r})")
        portfolio_id = int(row.id)
        # Read once, from the record, so it survives the restart. A peak that
        # reset on every restart would understate every later drawdown, and
        # understating drawdown is the direction that gets a strategy promoted.
        peak = recorded_peak_equity(record, portfolio_id)
        if not args.resume and last_recorded_session(record, portfolio_id) is not None:
            # Refused here rather than mid-run. Without this the first session
            # drives, decides, places orders and only then hits
            # `SnapshotExists` -- a correct refusal in a confusing place, with
            # a partly-driven run behind it.
            ap.error(
                f"{args.name!r} already has sessions recorded up to "
                f"{last_recorded_session(record, portfolio_id)}. Pass --resume to continue "
                "it, or --name something else to start a separate book; overwriting a "
                "recorded session is a contradiction, not an update"
            )
    if args.resume and record is not None:
        resume_after = last_recorded_session(record, portfolio_id)
        if resume_after is None:
            print("  nothing recorded for this portfolio yet, so this run starts flat")
        else:
            # Prices the record does not hold: a snapshot states cash and
            # equity as of its session, not what each holding last printed.
            prices = (
                {i: bar.close for i, bar in data.bars(resume_after).items()}
                if start <= resume_after <= end
                else {}
            )
            resume_from = load_portfolio_state(
                record,
                portfolio_id,
                as_of=dt.datetime.combine(resume_after, dt.time(20), tzinfo=dt.UTC),
                last_prices=prices,
            )
            ladder = load_ladder_state(record, portfolio_id)
            # **Orders in flight are restored, not dropped.** Every order is
            # decided at a close and fills at the next session's bars, so each
            # one is in flight when its process ends. Dropping them made a book
            # run one process per session place 379 orders over 144 sessions
            # and fill none (docs/PLAN_FROM_BOOK_2026-11-26.md).
            #
            # The reference bar is re-derived from the corpus rather than
            # stored: it is the decision session's bar, a price fact, and the
            # corpus is its authority. It must exist, because the driver only
            # submits for an instrument that printed that session.
            flights: list[OrderInFlight] = []
            for order in load_open_orders(record, portfolio_id):
                reference = data.bars(order.decided_on).get(order.request.instrument_id)
                if reference is None:
                    ap.error(
                        f"order {order.request.client_order_id} was decided on "
                        f"{order.decided_on}, and instrument {order.request.instrument_id} "
                        "has no bar that session. Its fill price would be estimated "
                        "against a different bar, so it is not restored on a guess"
                    )
                if order.request.is_entry:
                    if order.intended_stop is None:
                        ap.error(
                            f"entry {order.request.client_order_id} is in flight with no "
                            "intended stop recorded; it would fill with a stop decided "
                            "for no trade"
                        )
                    pending_stops[order.request.instrument_id] = order.intended_stop
                flights.append(
                    OrderInFlight(
                        request=order.request,
                        broker_order_id=order.broker_order_id,
                        reference_bar=reference,
                    )
                )
            in_flight = tuple(flights)
            if resume_from is not None and isinstance(data, SplicedSessionData):
                # **A holding the splice refused cannot be marked or stopped.**
                # Its bars are withheld, so the driver would carry it at its
                # last price for ever and its stop would never fire. That is a
                # control silently switched off, so the run stops instead and a
                # person decides.
                lost = sorted(
                    p.instrument_id
                    for p in resume_from.open_positions
                    if p.instrument_id in data.refused
                )
                if lost:
                    ap.error(
                        "held but refused by the splice, so neither marked nor stopped: "
                        + "; ".join(f"{i} ({data.refused[i]})" for i in lost)
                    )
            held = 0 if resume_from is None else len(resume_from.open_positions)
            print(
                f"  resuming after {resume_after}: {held} position(s), "
                f"{len(ladder)} with a recorded ladder, {len(in_flight)} order(s) in flight"
            )

    costs = ParticipationCostModel(config=config.costs)
    fills = BarFillModel(max_participation=Decimal("0.02"))
    broker = PaperBroker(
        account_id=ACCOUNT_ID,
        costs=costs,
        fills=fills,
        starting_cash=args.capital,
        settings=Settings(trading_mode=TradingMode.PAPER),
        symbols={v: k for k, v in resolved.items()},
    )
    if resume_from is not None:
        # The venue has no memory of its own, so without this the restored
        # book would reconcile against an empty one and halt on the first
        # session -- the simulation having forgotten, not a drift. See
        # `PaperBroker.restore` for what that costs: at the restart boundary
        # both books come from the same rows, so the first session back cannot
        # detect a drift incurred across the restart.
        broker.restore(
            cash=resume_from.cash,
            holdings={
                # Signed, as the venue reports it: a short restores negative.
                position.instrument_id: (
                    position.sign * position.quantity,
                    position.average_entry_price,
                )
                for position in resume_from.open_positions
            },
            orders=in_flight,
        )
    service = BrokerExecutionService(
        broker=broker,
        session=session,
        # Looser than the unit tests': ten years of commission splits on
        # hundreds of fills accumulate more rounding than a two-fill test, and
        # a tolerance tight enough to halt on that would measure arithmetic
        # noise rather than drift. Stated because a tolerance nobody chose is a
        # tolerance nobody can defend.
        price_tolerance=Decimal("0.01"),
        cash_tolerance=Decimal("1.00"),
    )
    # The Retirement books run what §38 measured -- `build_engine`'s sizer
    # (with costs) and `base_rules` -- plus the two rules the owner armed on
    # 2026-12-08, which never bound in §38's sets. The swing book's set is
    # unchanged.
    retirement_cycle = (
        None
        if arm is None
        else PortfolioCycle(
            sizer=RiskBasedSizer(
                sizing=config.sizing,
                risk=config.risk,
                max_participation=Decimal("0.02"),
                costs=config.costs,
            ),
            engine=MostRestrictiveEngine(
                rule_set=(*base_rules(config), *armed_rules(config)), sizing=config.sizing
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=config.exits),
        )
    )
    driver = LiveShapedSession(
        cycle=retirement_cycle
        or PortfolioCycle(
            sizer=RiskBasedSizer(
                sizing=config.sizing, risk=config.risk, max_participation=Decimal("0.02")
            ),
            engine=MostRestrictiveEngine(
                rule_set=(
                    PortfolioHeatRule(config=config.risk),
                    MaxPositionsRule(config=config.risk),
                    PositionSizeRule(
                        max_position_pct_of_equity=config.sizing.max_position_pct_of_equity
                    ),
                    GrossExposureRule(config=config.risk),
                    SectorExposureRule(config=config.risk, sectors=sectors),
                    # Armed 2026-12-08 on the owner's approval, after the
                    # registered measurement (docs/ARM_RISK_RULES_RESULTS_
                    # 2026-12-08.md). `DrawdownHaltRule` was measured too and
                    # declined: with no reset it froze the book in cash, 4.15%
                    # -> 0.42% a year on this strategy.
                    *armed_rules(config),
                ),
                sizing=config.sizing,
            ),
            ranker=DiversityAwareRanker(
                correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
            ),
            ladder=StopLadder(config=config.exits),
        ),
        service=service,
        broker=broker,
        portfolio_id=portfolio_id,
        initial_capital=args.capital,
        resume_from=resume_from,
        ladder_state=ladder,
        pending_stops=pending_stops,
    )

    sessions = list(data.sessions(start, end))
    if resume_after is not None:
        already = [day for day in sessions if day <= resume_after]
        sessions = [day for day in sessions if day > resume_after]
        # **Walked, not skipped.** The moving averages are a function of prices
        # alone and so are re-derivable -- but only by being shown the same
        # sessions in the same order. Jumping straight to the first new session
        # would leave `_was_above` empty and manufacture a crossing on it.
        # Nothing here decides: the candidates are discarded.
        for day in already:
            data.candidates(day)
            # The ATR the trailing stop reads is re-derived the same way, for
            # the same reason (`LiveShapedSession.atr`).
            driver.observe_without_deciding(data.bars(day), data.splits_on(day))
        print(f"  replayed {len(already):,} recorded sessions through the signal, deciding nothing")
    elif decide_from is not None:
        warm = [day for day in sessions if day < decide_from]
        sessions = [day for day in sessions if day >= decide_from]
        # The same walk as a resume, for the same reason: the signal must see
        # every session in order before its first decision.
        for day in warm:
            data.candidates(day)
            driver.observe_without_deciding(data.bars(day), data.splits_on(day))
        print(f"  warmed the signal on {len(warm):,} sessions, deciding nothing")
    print(f"\ndriving {len(sessions):,} sessions with the venue as the book ...")
    t0 = time.time()
    clean = 0
    orders = 0
    filled = 0
    halted_on: dt.date | None = None
    quiet = 0
    opened = updated = closed = 0
    refused = 0
    stopped = 0
    executions = 0
    observed = 0
    written = 0
    for session_date in sessions:
        bars = data.bars(session_date)
        candidates = data.candidates(session_date)
        outcome = driver.run_session(
            session_date,
            bars,
            candidates,
            data.splits_on(session_date),
        )
        orders += outcome.orders_placed
        filled += len(outcome.fills)
        if outcome.discrepancies == 0:
            clean += 1
        if not outcome.fills and not outcome.orders_placed:
            quiet += 1
        if record is not None:
            # **Written even on a halted session, and even on a quiet one.**
            # The book at the moment of a halt is the evidence; and
            # `risk_snapshots` exists for the quiet periods, which is where it
            # answers "was that drawdown a control failure or a run of losses?"
            state = driver.state()
            peak = state.equity if peak is None else max(peak, state.equity)
            change = sync_positions(
                record,
                portfolio_id,
                state.open_positions,
                driver.ladder(),
                closed_on=session_date,
            )
            opened += change.opened
            updated += change.updated
            closed += change.closed
            sync_orders(
                record,
                portfolio_id,
                broker.order_history(),
                driver.intended_stops(),
                decided_at=dt.datetime.combine(session_date, dt.time(20), tzinfo=dt.UTC),
            )
            # After the orders, which the fills are written against. Without
            # these the book could not say what any closed trade made.
            executions += sync_executions(
                record,
                portfolio_id,
                outcome.fills,
                account_id=ACCOUNT_ID,
                session_date=session_date,
            )
            decision = driver.last_decision()
            if decision is not None:
                # What the session turned down, beside what it did. The two
                # belong to one transaction: a book that recorded the trades
                # and lost the refusals would look more decisive than it was.
                wrote = record_decision(record, portfolio_id, decision)
                refused += wrote.declined
                stopped += wrote.stops
            if broker.session_borrow:
                record_borrow(
                    record,
                    portfolio_id,
                    session_date,
                    broker.session_borrow,
                    annual_rate=broker.borrow_annual_rate,
                )
            # What the rule held for every security it watches, beside what it
            # raised: the Opportunities screen's rows. Read from the rule that
            # decided, after this session, never re-derived (see
            # `tradeit.opportunity.screen`).
            if arm is None:  # the swing rule's rows; a Retirement book has none
                observed += record_rule_observations(
                    record,
                    portfolio_id,
                    observe_crossover(
                        rule,
                        session_date,
                        universe_ids,
                        printed=bars.keys(),
                        crossed_up={c.score.instrument_id for c in candidates},
                        # Only the splice refuses securities; a corpus-only run
                        # shows the rule every one it loaded.
                        excluded=data.refused if isinstance(data, SplicedSessionData) else {},
                    ),
                )
            record_portfolio_snapshot(record, state, session_date=session_date, peak_equity=peak)
            record_risk_snapshot(
                record,
                build_snapshot(
                    state,
                    config.risk,
                    session_date=session_date,
                    peak_equity=peak,
                    sectors=sectors,
                    strategy_config_digest=config.digest,
                ),
            )
            # Committed per session, not at the end. A run that writes once at
            # the end has not been shown to survive anything: the thing it has
            # to survive is being killed mid-run.
            record.commit()
            written += 1
        if outcome.halted:
            halted_on = session_date
            print(f"\n  HALTED on {session_date} after {outcome.discrepancies} discrepancies:")
            for item in service.halt_reason(driver.portfolio_id):
                print(f"    {item.describe()}")
            break
    elapsed = time.time() - t0

    print(f"\n  {clean:,} of {len(sessions):,} sessions reconciled clean [{elapsed:.1f}s]")
    print(f"  {orders:,} orders placed, {filled:,} fills received")
    print(f"  {quiet:,} sessions did nothing at all")
    print(
        f"  {driver.premise_failed:,} entries gapped through the stop they were decided\n"
        "    with. The backtester REFUSES those outright; a live system cannot,\n"
        "    because the shares are already bought -- so the stop is placed below the\n"
        "    fill and the premise failure is counted."
    )
    print(f"  final equity {driver.equity:,.2f} from {args.capital:,}")
    print(f"  broker equity {broker.equity:,.2f}, positions {len(broker.list_positions())}")
    if record is not None:
        peak_text = "none recorded" if peak is None else f"{peak:,.2f}"
        print(
            f"\n  {written:,} sessions written to {args.record} as portfolio {portfolio_id}\n"
            f"    positions: {opened:,} opened, {updated:,} updated, {closed:,} closed\n"
            f"    declined : {refused:,} candidate(s), each journalled with its reason\n"
            f"    fills    : {executions:,} written against their orders\n"
            f"    watched  : {observed:,} rule observation(s), for Opportunities\n"
            f"    stops    : {stopped:,} holding-session(s), where each stop stood and why\n"
            f"    peak equity {peak_text}"
        )
        print(
            f"    re-run with --record {args.record} --name {args.name} --resume to\n"
            "    continue this book from the session after the last one written."
        )

    if halted_on is None and sessions and clean == len(sessions):
        print(
            "\n  Our model and the broker's book agreed on every session of a run where\n"
            "  the broker owned the book. That is the loop working, and it is a\n"
            "  different claim from the replay's: the replay showed identical fills for\n"
            "  identical orders, this shows our BELIEF about the book never drifted."
        )
    elif halted_on is not None:
        print(
            "\n  The halt fired. That is the control working, and the drift above is the\n"
            "  finding -- not a failed run."
        )
    session.rollback()
    if record is not None:
        record.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
