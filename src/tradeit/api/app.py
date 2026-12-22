"""The read side: answering *why*, from the record rather than from inference.

Phase 10 asks for a service over produced results, and its assistant
*"operates over the platform's own structured data and provenance and explains
decisions the system actually made -- it never invents a reason. If the system
cannot reconstruct why something happened, the correct answer is that it cannot,
and the assistant says so."*

This is the layer that makes that possible, and three of the roadmap's
constraints are enforced here rather than left to whoever builds the UI.

**Read-only over everything it reports.** :func:`create_app` opens its session
factory for reads. The write routes are the strategy builder's drafts (ADR-0041)
and which browsers want the nightly notification (ADR-0043); each is off unless
the service is started with a place to put them, and neither can reach a record.
The roadmap says of the news surface that it "has no trading authority"; the
same applies to the whole service. A dashboard that can place an order is a
trading system with a chart attached.

**No global buy/sell score, and none can be added here.** The per-ticker panel
must present Day, Swing and Retirement as *separate conclusions* --
*"a stock may be attractive long-term and unattractive as a swing; that is
information, not a contradiction"*. So nothing in this module aggregates across
horizons, and :func:`session_detail` returns each horizon's record separately
when more than one exists.

**It reports what it cannot explain.** Every session response carries
``missing``, straight from
:func:`~tradeit.observability.record.reconstruct`. An endpoint that returned an
empty list for an unlogged session would be the single most dangerous answer
this service can give: it reads as "nothing happened".

What it deliberately does not do
--------------------------------

**No valuation callout and no news.** Both are Phase 10 capabilities and both
need something that does not exist yet -- a fundamentals-backed valuation
history, and a news source with honest publication timestamps. A callout is
*"never shipped without the reasoning that produced it"*, so shipping the route
before the reasoning exists would invert that.

**No assistant.** The assistant is only as honest as this record, and the record
is one backtest old. The endpoints below are what it would read; it is not
written against a substrate this thin.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import InstrumentedAttribute, Session, load_only, sessionmaker

from tradeit.api.announcements_route import stock_announcements
from tradeit.api.ask_route import ask_answer, ask_index
from tradeit.api.changes_route import session_changes
from tradeit.api.evidence_route import walkforward_payload
from tradeit.api.filings_route import filings_payload
from tradeit.api.forward_route import forward_payload
from tradeit.api.freshness import due_sessions_after
from tradeit.api.fundamentals_route import fundamentals_payload
from tradeit.api.opportunities_route import opportunities_payload, stock_reading
from tradeit.api.page import PAGE
from tradeit.api.paper_route import book_identity, holding_payload, paper_payload
from tradeit.api.plan_route import plan_payload
from tradeit.api.prices_route import DEFAULT_POINTS, MAX_POINTS, prices_payload
from tradeit.api.provenance_route import provenance_payload
from tradeit.api.retirement_route import retirement_draws, retirement_reading
from tradeit.api.securities_route import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    SORTS,
    securities_payload,
)
from tradeit.api.strategies_route import (
    builder_payload,
    check_draft,
    compare_versions,
    save_version,
    strategies_payload,
)
from tradeit.api.valuation_route import search_securities, valuation_payload
from tradeit.backtesting.ledger_file import DEFAULT_LEDGER
from tradeit.observability.record import reconstruct
from tradeit.research01.industry import industry_comparison
from tradeit.storage.tables import (
    BacktestRun,
    BacktestTrade,
    Execution,
    JournalEntry,
    OpportunityScore,
    Portfolio,
    RunManifest,
    SymbolMapping,
)
from tradeit.strategy.store import DEFAULT_ROOT as DEFAULT_STRATEGIES
from tradeit.webpush import PhoneBook, SentLog, notify, valid_subscription

__all__ = ["STATIC_ROOT", "create_app"]

#: Where `vite build` puts the compiled front end. Inside the package so that
#: `pip install` carries it, which is why the bundle is committed: an operator
#: must not need Node to run the dashboard.
STATIC_ROOT = Path(__file__).resolve().parent / "static"

#: Why an instrument may have no ticker in a response. Spelled out rather than
#: returned as ``null``, because the two readings of a bare null -- "this
#: security has no ticker" and "nobody recorded one here" -- are different
#: facts and only the second is ever true. Measured 2026-11-16: all three
#: decision records on this machine hold **zero** ``symbol_mappings`` rows, so
#: this is the normal answer rather than an edge case.
NO_TICKER = "no symbol_mappings row in this record; the ticker is unrecorded, not absent"


def _get_session(request: Request) -> Iterator[Session]:
    """A session for one request, taken from the app rather than a closure.

    **Module-level on purpose, and this is not style.** This file uses
    ``from __future__ import annotations``, so every annotation is a string
    that FastAPI resolves against the *module* globals. A dependency alias
    defined inside ``create_app`` is invisible to that lookup, and the failure
    is silent in the worst way: FastAPI cannot see the ``Depends`` and
    reinterprets the parameter as a **required query parameter**, so every
    route answers `{"detail": [{"type": "missing", "loc": ["query",
    "session"]}]}`. Found by calling `/health` and getting a validation error
    instead of a status.
    """
    factory: sessionmaker[Session] = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        # Rolled back rather than committed on the way out. Nothing here
        # writes, and a rollback makes that structural instead of trusted: a
        # future route that accidentally added a row could not persist it.
        session.rollback()
        session.close()


SessionDep = Annotated[Session, Depends(_get_session)]


#: The run label `scripts/record_decisions.py` writes for a record built over
#: research-01. The record has no data snapshot rows, so this label is the only
#: place it states which corpus its instrument ids belong to.
RESEARCH01_RUNS = "research01"


def _declares_research01(session: Session) -> bool:
    """Whether every run in this record says it read research-01.

    **The condition for borrowing the corpus's tickers.** The record's
    instrument ids are the corpus's security ids only if the record was built
    over that corpus; a record from another corpus would get confident wrong
    names. All runs must say so -- one that does not, or none at all, and the
    ids stay unnamed.
    """
    labels = session.execute(select(RunManifest.code_version)).scalars().all()
    return bool(labels) and all(
        label is not None and str(label).startswith(RESEARCH01_RUNS) for label in labels
    )


def _corpus_names(
    record: Session,
    corpus_factory: Callable[[], Session] | None,
    wanted: dict[int, dt.date],
) -> dict[int, str]:
    """Tickers from the corpus, each as of its own date, for a research-01 record.

    Date-correct, which is what `_tickers_for` could not be: a security's
    ticker on the session being labelled, and none when two claim it.
    """
    if corpus_factory is None or not wanted or not _declares_research01(record):
        return {}
    from tradeit.api.paper_route import tickers_on

    corpus = corpus_factory()
    try:
        out: dict[int, str] = {}
        by_day: dict[dt.date, list[int]] = {}
        for instrument_id, day in wanted.items():
            by_day.setdefault(day, []).append(instrument_id)
        for day, ids in by_day.items():
            out.update(tickers_on(corpus, ids, day))
        return out
    finally:
        corpus.rollback()
        corpus.close()


def _tickers_for(session: Session, ids: list[int]) -> dict[int, str]:
    """Resolve instrument ids to tickers, and leave out what cannot be resolved.

    **Absence from the returned mapping is the signal**, which is why this
    returns only what it found rather than a dict of ``id -> str | None``. The
    caller attaches :data:`NO_TICKER` to the gaps, so a reader is told the
    ticker is *unrecorded* rather than shown a blank that reads as *untickered*.

    **An instrument with more than one mapping is left unresolved.** That is
    the fail-closed rule the rest of the system runs on applied to a display
    field: a security whose ticker changed, or whose ticker was reused, has
    several rows here and picking one --- the newest, say --- would put a
    confident wrong label on a chart. Labelling a 2004 score with a ticker the
    security only carried in 2019 is precisely the splice the identity
    architecture exists to prevent, and a dashboard is where somebody would
    believe it. Interval-correct resolution needs the session date of the row
    being labelled, which is a per-row question this per-instrument helper
    cannot answer; until a route needs it, ambiguity is reported instead.
    """
    if not ids:
        return {}
    rows = session.execute(
        select(SymbolMapping.instrument_id, SymbolMapping.ticker).where(
            SymbolMapping.instrument_id.in_(ids)
        )
    ).all()
    found: dict[int, str] = {}
    ambiguous: set[int] = set()
    for instrument_id, ticker in rows:
        key = int(instrument_id)
        if key in found and found[key] != ticker:
            ambiguous.add(key)
        found[key] = ticker
    for key in ambiguous:
        del found[key]
    return found


#: What a record that predates migration 0020 is missing, and why it matters.
#: `opportunity_scores` gained `mandate` and `timeframe` in that migration;
#: rows written before it carry no horizon at all. That is not a display
#: nicety -- `check_recorded_scores` refuses to certify a population
#: containing unattributable rows, because "90% Swing and 10% unlabelled" is
#: a Swing population plus an unknown, and the unknown is exactly what a later
#: study would silently absorb.
PRE_HORIZON_NOTE = (
    "this record predates migration 0020, so its scores carry no recorded "
    "horizon. They are reported as `unrecorded` rather than assumed to be "
    "Swing: a row with no horizon is unattributable, and a population "
    "containing unattributable rows cannot be certified as any horizon"
)


#: The score columns every schema generation has. Selecting the whole ORM
#: entity emits `SELECT` for `mandate` and `timeframe` as well, which a record
#: written before migration 0020 does not have -- so the read fails at the
#: driver and the route answers 500.
#:
#: **This is the fix for the cause rather than the instances.** The first
#: attempt patched two routes and left three others raising the same error
#: from the same line of SQL, which is the shape of defect that comes back.
#: Every read of a score now names its columns.
SCORE_COLUMNS_IN_EVERY_SCHEMA = (
    "id",
    "instrument_id",
    "session_date",
    "direction",
    "total",
    "components",
    "rank",
)


def _score_columns() -> tuple[InstrumentedAttribute[Any], ...]:
    """The score attributes safe to load against any schema generation."""
    return tuple(getattr(OpportunityScore, name) for name in SCORE_COLUMNS_IN_EVERY_SCHEMA)


def _records_horizons(session: Session) -> bool:
    """Whether this record's `opportunity_scores` carries a `mandate` column.

    **Asked rather than assumed.** Querying `mandate` against a record written
    before migration 0020 raises `no such column` and the route answers 500 --
    which reads to an operator as a broken service rather than as an older
    database, and sends them to the logs instead of to the answer.

    Inspected on the live connection rather than inferred from a migration
    version, because the question is what this file actually has.
    """
    from sqlalchemy import inspect as sa_inspect

    bind = session.get_bind()
    columns = sa_inspect(bind).get_columns(OpportunityScore.__tablename__)
    return any(column["name"] == "mandate" for column in columns)


_LATEST_CAPTURE = text(
    "select session_date, close from ohlcv_bars where timeframe = '1d' "
    "and instrument_id = :id order by session_date desc, knowledge_time desc limit 1"
)


def _with_price_age(
    payload: dict[str, Any],
    security_id: int,
    forward_factory: Callable[[], Session] | None,
) -> dict[str, Any]:
    """Say how old the valuation's price is, and what the capture saw since.

    The corpus's prices end where its last load ended (2026-09-04 when this was
    written) while the nightly capture runs to last night. The page showed the
    corpus close as the stock's price, and a chart axis ending in "today",
    with nothing to say the figure was twelve weeks old.

    The valuation's own price is kept, because every multiple on the page was
    computed from it; replacing it would make the page disagree with itself.
    The newer close is reported beside it. The forward record and the corpus
    share one id space -- the capture resolves its symbols to corpus security
    ids -- so the lookup is by the same id.
    """
    price = payload.get("price")
    if isinstance(price, dict) and price.get("session"):
        price["sessions_behind"] = due_sessions_after(
            dt.date.fromisoformat(str(price["session"])[:10])
        )[0]
    payload["latest_capture"] = None
    if forward_factory is None:
        return payload
    forward = forward_factory()
    try:
        row = forward.execute(_LATEST_CAPTURE, {"id": security_id}).first()
    finally:
        forward.rollback()
        forward.close()
    if row is not None:
        day = dt.date.fromisoformat(str(row.session_date)[:10])
        payload["latest_capture"] = {
            "close": float(row.close),
            "session": day.isoformat(),
            "sessions_behind": due_sessions_after(day)[0],
        }
    return payload


def _fills_for(session: Session, order_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Each order's executions, whichever session they landed on."""
    if not order_ids:
        return {}
    rows = session.execute(
        select(Execution.order_id, Execution.session_date, Execution.quantity, Execution.price)
        .where(Execution.order_id.in_(order_ids))
        .order_by(Execution.session_date, Execution.id)
    ).all()
    out: dict[int, list[dict[str, Any]]] = {}
    for order_id, day, quantity, price in rows:
        out.setdefault(int(order_id), []).append(
            {"session_date": day.isoformat(), "quantity": str(quantity), "price": str(price)}
        )
    return out


def _refusals_in(context: Any) -> list[dict[str, Any]]:
    """The refusals a journal entry lists, skipping anything not shaped as one."""
    if not isinstance(context, dict):
        return []
    rejected = context.get("rejected")
    if not isinstance(rejected, list):
        return []
    return [
        {"instrument_id": int(item["instrument_id"]), "reason": str(item.get("reason") or "")}
        for item in rejected
        if isinstance(item, dict) and item.get("instrument_id") is not None
    ]


def _horizons_for(session: Session, ids: list[int]) -> dict[int, list[str]]:
    """Which horizons each instrument has a recorded conclusion at.

    A ``NULL`` mandate becomes ``"unrecorded"`` rather than being dropped or
    folded into Swing: those rows predate migration 0020 and nobody wrote down
    what they were. Dropping them would under-report what the record holds;
    folding them into Swing would be an invention.
    """
    if not ids:
        return {}
    if not _records_horizons(session):
        # Every row is unattributable, which is the honest answer rather than
        # an error. See PRE_HORIZON_NOTE.
        return {key: ["unrecorded"] for key in ids}
    rows = session.execute(
        select(OpportunityScore.instrument_id, OpportunityScore.mandate)
        .where(OpportunityScore.instrument_id.in_(ids))
        .distinct()
    ).all()
    out: dict[int, list[str]] = {}
    for instrument_id, mandate in rows:
        out.setdefault(int(instrument_id), []).append(mandate or "unrecorded")
    for value in out.values():
        value.sort()
    return out


def create_app(
    dsn: str,
    corpus_dsn: str | None = None,
    forward_dsn: str | None = None,
    declaration: Path | None = None,
    paper_dsn: str | None = None,
    *,
    strategies: Path | None = DEFAULT_STRATEGIES,
    strategies_writable: bool = False,
    ledger: Path | None = DEFAULT_LEDGER,
    more_paper_dsns: Sequence[str] = (),
    walkforward_dsn: str | None = None,
    notifications: Path | None = None,
) -> FastAPI:
    """Build the service over one decision record.

    ``strategies`` is the definition store the builder reads, and writes only
    when ``strategies_writable`` -- the one thing this service may write, with
    trial registrations to come (ADR-0041 decision 5). The default is read-only,
    so a service built in a test or a script cannot write the repository's
    store by accident.

    ``walkforward_dsn`` is the record holding the year-by-year tests, when it
    is not the one in ``dsn``. They are written by different scripts into
    different files: the whole-period record holds the decisions and one run,
    the robustness record holds 53 runs and no decisions. With one connection
    for both, the dashboard could show either the decisions or the yearly
    tests and reported the other as never run (found 2026-12-15).

    ``notifications`` is the file of browsers to notify after the nightly run
    (ADR-0043). Without it those routes answer 501 and nothing is written.

    ``dsn`` is required and has no default. The record and the corpus are
    different databases, and a service that defaulted to the configured DSN
    would read whichever one happened to be configured — the confusion
    `tradeit status` had to be fixed for, where every row read UNKNOWN because
    it was pointed at the wrong database without saying so.
    """
    engine = create_engine(dsn, future=True)
    factory = sessionmaker(bind=engine, future=True)
    walkforward_engine = (
        engine if walkforward_dsn is None else create_engine(walkforward_dsn, future=True)
    )
    walkforward_factory = sessionmaker(bind=walkforward_engine, future=True)
    # The corpus is a **second, optional** connection, and separate from the
    # record on purpose. The record holds what the system decided; the corpus
    # holds what the world did. Measured 2026-11-17: the decision record has
    # zero rows in `securities`, `security_price_facts` and
    # `security_fundamental_facts`, so a valuation route pointed at it would
    # answer "no data" forever and read as a gap in the corpus rather than a
    # service wired to the wrong database.
    corpus_factory: sessionmaker[Session] | None = None
    if corpus_dsn is not None:
        corpus_factory = sessionmaker(bind=create_engine(corpus_dsn, future=True), future=True)
    # A **third** connection, and the only one holding data that changes. The
    # nightly capture writes `forward.sqlite`, which is a different file from
    # every record this service could previously open — which is exactly why
    # the one live part of the system had no web surface at all.
    forward_factory: sessionmaker[Session] | None = None
    if forward_dsn is not None:
        forward_factory = sessionmaker(bind=create_engine(forward_dsn, future=True), future=True)
    # Rendered through SQLAlchemy's own URL rather than printed, because the
    # page displays it and a Postgres DSN carries a password. `hide_password`
    # is the library's redaction and is used instead of a hand-rolled one: the
    # rule that no credential is ever printed or logged does not get a weaker
    # implementation just because this one goes to a local browser.
    record_label = engine.url.render_as_string(hide_password=True)

    app = FastAPI(
        title="TradeIt research interface",
        description=(
            "Read-only. Reports what the system decided and what it cannot "
            "explain. No trading authority."
        ),
        version="0.1.0",
    )
    app.state.session_factory = factory
    app.state.corpus_factory = corpus_factory
    # A **fourth** input, and the only one that is not a database. Nothing in
    # this repository writes a `portfolios` or `positions` row, so the holdings
    # a plan is made against are declared by the operator in a file. Reading
    # them from storage would produce a confident plan for an empty portfolio,
    # indistinguishable from a portfolio that genuinely holds nothing.
    app.state.declaration = declaration
    app.state.forward_factory = forward_factory
    # A **fifth**, and the one the dashboard opens on: the paper book the
    # nightly run records. Opened read-only by the caller's DSN; nothing in
    # this service writes to it.
    paper_factory: sessionmaker[Session] | None = None
    if paper_dsn is not None:
        paper_factory = sessionmaker(bind=create_engine(paper_dsn, future=True), future=True)
    app.state.paper_factory = paper_factory
    # Further paper books -- the Retirement ones, each in its own file -- shown
    # on Today beside the first. Every other paper route (Opportunities, Ask,
    # a holding) reads the first book only, which is the swing book.
    more_paper = tuple(
        sessionmaker(bind=create_engine(extra, future=True), future=True)
        for extra in more_paper_dsns
    )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> HTMLResponse:
        """The screen, served from this process so it needs no network at all.

        ``include_in_schema=False`` keeps it out of the OpenAPI document: it
        is a view over the routes below, not a route anything should call.

        **`PAGE` remains as the fallback**, for a source checkout whose bundle
        has not been built. `pip install` carries the committed bundle, so an
        operator never needs Node; a developer who has just cloned and not yet
        run `npm run build` still gets a working dashboard rather than a 404.
        """
        built = STATIC_ROOT / "index.html"
        if built.is_file():
            # **`no-store`, and this is not belt-and-braces.** Vite hashes
            # every asset filename and `emptyOutDir` deletes the previous
            # build, so a browser holding a cached `index.html` after a
            # rebuild asks for a bundle that no longer exists and renders
            # nothing at all -- a white screen, with the server healthy and
            # every JSON route answering. Found by rebuilding and watching a
            # stale page serve the previous figures.
            #
            # The hashed assets themselves are immutable and cache normally;
            # it is only the entry document that must never be reused.
            return HTMLResponse(
                built.read_text(encoding="utf-8"),
                headers={"cache-control": "no-store, must-revalidate"},
            )
        return HTMLResponse(PAGE, headers={"cache-control": "no-store"})

    @app.get("/health")
    def health(session: SessionDep) -> dict[str, Any]:
        """Whether the record is reachable, and whether it holds anything.

        Two separate facts, reported separately. A reachable but empty record is
        not healthy for this service's purpose, and one number covering both
        would hide which it was.
        """
        # One narrow column, not the entity: `/health` must answer on any
        # schema generation, and a health check that 500s is the least useful
        # failure available.
        scores = session.execute(select(OpportunityScore.id).limit(1)).first() is not None
        runs = session.execute(select(BacktestRun)).first() is not None
        return {
            "reachable": True,
            # Which record this is. There are several on this machine and they
            # hold different runs; a screen that did not say which one it was
            # reading would let a reader attribute one record's results to
            # another. Password-redacted at construction.
            "record": record_label,
            # Null when the yearly tests are read from `record` itself.
            "walkforward": (
                None
                if walkforward_dsn is None
                else walkforward_engine.url.render_as_string(hide_password=True)
            ),
            "corpus_attached": corpus_factory is not None,
            "forward_attached": forward_factory is not None,
            "paper_attached": paper_factory is not None,
            "has_scores": scores,
            "has_runs": runs,
            "note": (
                None
                if (scores or runs)
                else "the record is reachable and empty; nothing has been recorded yet"
            ),
        }

    @app.get("/runs")
    def runs(session: SessionDep) -> list[dict[str, Any]]:
        """Every recorded run, with its metrics and whether it was out of sample.

        **Two trade counts, reported separately and never reconciled here.**
        ``trades_recorded`` is counted from ``backtest_trades``;
        ``trade_count_column`` is what the run row claims. They agree for
        anything written after 2026-11-16, when the writer was fixed to
        populate the column at all --- it is ``NOT NULL DEFAULT 0``, so for
        every run recorded before then it reads **0 beside real trade rows**
        (1,402, 106 and 17,392 across the three records on this machine).

        Substituting the counted value silently would have been the easier
        move and the wrong one: it would repair the display of a record that
        is still wrong on disk, and the next reader to query the table
        directly would get the old answer with nothing to warn them.
        ``trade_count_disagrees`` names it instead.
        """
        rows = session.execute(select(BacktestRun).order_by(BacktestRun.id)).scalars().all()
        counted: dict[int, int] = {
            int(run_id): int(n)
            for run_id, n in session.execute(
                select(BacktestTrade.backtest_run_id, func.count())
                .group_by(BacktestTrade.backtest_run_id)
                .where(BacktestTrade.backtest_run_id.in_([row.id for row in rows]))
            ).all()
        }
        out: list[dict[str, Any]] = []
        for row in rows:
            recorded = int(counted.get(row.id, 0))
            out.append(
                {
                    "id": row.id,
                    "name": row.name,
                    "status": row.status,
                    "start": row.start_date.isoformat(),
                    "end": row.end_date.isoformat(),
                    "universe": row.universe,
                    "is_out_of_sample": row.is_out_of_sample,
                    "run_manifest_id": row.run_manifest_id,
                    "trades_recorded": recorded,
                    "trade_count_column": row.trade_count,
                    "trade_count_disagrees": (
                        None
                        if row.trade_count == recorded
                        else (
                            f"the run row claims {row.trade_count} trades and "
                            f"{recorded} backtest_trades rows reference it; the "
                            "column was not written before 2026-11-16"
                        )
                    ),
                    "metrics": {
                        "total_return_pct": row.total_return_pct,
                        "cagr": row.cagr,
                        "max_drawdown_pct": row.max_drawdown_pct,
                        "sharpe": row.sharpe,
                        "win_rate": row.win_rate,
                        "profit_factor": row.profit_factor,
                        "exposure_pct": row.exposure_pct,
                        "benchmark_return_pct": row.benchmark_return_pct,
                    },
                    # `statistically_meaningful` is `trade_count >= 30`. Applied
                    # to the counted rows, never to the column, or a repaired
                    # record would still read "not enough trades to interpret".
                    "statistically_meaningful": recorded >= 30,
                }
            )
        return out

    @app.get("/instruments")
    def instruments(
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=2000)] = 200,
    ) -> dict[str, Any]:
        """Which securities this record has anything to say about.

        **Added because the service could not be navigated.** Every other
        per-security route keys on ``instrument_id``, and nothing returned one:
        a reader had to already know the id of the thing they wanted to look
        up, which means the only way in was a direct SQL query against the
        record the service exists to stand in front of.

        Ordered by how much is recorded, not alphabetically. A list sorted by
        id puts the emptiest rows first and buries the securities with
        something to show.
        """
        rows = session.execute(
            select(
                OpportunityScore.instrument_id,
                func.count().label("scores"),
                func.min(OpportunityScore.session_date),
                func.max(OpportunityScore.session_date),
            )
            .group_by(OpportunityScore.instrument_id)
            .order_by(func.count().desc(), OpportunityScore.instrument_id)
            .limit(limit)
        ).all()
        ids = [int(row[0]) for row in rows]
        tickers = _tickers_for(session, ids)
        # The record's own mappings first; for the rest, the corpus's ticker on
        # the instrument's last scored session, when the record says it was
        # built over that corpus.
        borrowed = _corpus_names(
            session,
            corpus_factory,
            {int(row[0]): row[3] for row in rows if int(row[0]) not in tickers},
        )
        horizons = _horizons_for(session, ids)
        return {
            "returned": len(rows),
            "instruments": [
                {
                    "instrument_id": int(row[0]),
                    "ticker": tickers.get(int(row[0])) or borrowed.get(int(row[0])),
                    # Null whenever a ticker was found: a note here is read as
                    # a warning ("Ticker unrecorded"), so where a ticker came
                    # from is a separate field.
                    "ticker_note": (
                        None if int(row[0]) in tickers or int(row[0]) in borrowed else NO_TICKER
                    ),
                    "ticker_source": (
                        "record"
                        if int(row[0]) in tickers
                        else f"research corpus, as of {row[3].isoformat()}"
                        if int(row[0]) in borrowed
                        else None
                    ),
                    "scores": int(row[1]),
                    "first_session": row[2].isoformat(),
                    "last_session": row[3].isoformat(),
                    # Which horizons this security has a conclusion at, and no
                    # aggregate across them. The list is the answer; a count
                    # would invite "3 of 3" being read as agreement.
                    "horizons": horizons.get(int(row[0]), []),
                }
                for row in rows
            ],
            "note": (
                "securities with at least one recorded score, most-recorded "
                "first. No ranking is implied: this orders by how much the "
                "record holds, not by how attractive anything is."
            ),
        }

    @app.get("/sessions")
    def sessions(
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=2000)] = 200,
    ) -> dict[str, Any]:
        """Which sessions this record has anything to say about, newest first.

        The companion to ``/instruments`` and added for the same reason:
        ``GET /sessions/{date}`` needed a date nothing would tell you.

        **This lists sessions that produced scores, which is not the same as
        sessions that can be walked end to end.** A date appearing here says
        only that something was recorded on it; whether the chain from score
        to execution is complete is what ``/sessions/{date}`` answers, through
        ``missing``. Folding that in would mean running the full
        reconstruction for every date to build a menu, and would let an
        incomplete session disappear from the list rather than be found and
        shown as incomplete.
        """
        rows = session.execute(
            select(OpportunityScore.session_date, func.count())
            .group_by(OpportunityScore.session_date)
            .order_by(OpportunityScore.session_date.desc())
            .limit(limit)
        ).all()
        return {
            "returned": len(rows),
            "sessions": [
                {"session_date": row[0].isoformat(), "scores": int(row[1])} for row in rows
            ],
            "note": (
                "sessions with at least one recorded score. Presence here is "
                "not a claim that the session can be walked end to end; read "
                "`missing` on the session itself for that."
            ),
        }

    @app.get("/walkforward")
    def walkforward() -> dict[str, Any]:
        """Every in-sample window paired with its own out-of-sample test.

        Reads the walk-forward record when one is attached, otherwise the
        decision record. The robustness record holds 53
        runs in 26 pairs; a record holding a single run returns no windows,
        which is the correct answer rather than an error.

        **The pairing lives in the run name and nowhere else** — there is no
        column joining a window to its own out-of-sample test — which is why
        `/runs` could list all 53 and show none of the structure.
        """
        session = walkforward_factory()
        try:
            return walkforward_payload(session)
        finally:
            session.rollback()
            session.close()

    @app.get("/runs/{run_id}/trades")
    def run_trades(
        run_id: int,
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        """The trades of one run, with their P&L and the score each came from."""
        run = session.get(BacktestRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"no run {run_id}")
        rows = (
            session.execute(
                select(BacktestTrade)
                .where(BacktestTrade.backtest_run_id == run_id)
                .order_by(BacktestTrade.entry_date)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        total = session.execute(
            select(BacktestTrade).where(BacktestTrade.backtest_run_id == run_id)
        ).all()
        return {
            "run_id": run_id,
            "returned": len(rows),
            # Reported so a truncated page cannot be mistaken for the whole run.
            "total": len(total),
            "trades": [
                {
                    "instrument_id": row.instrument_id,
                    "side": row.side,
                    "entry_date": row.entry_date.isoformat(),
                    "exit_date": row.exit_date.isoformat(),
                    "exit_reason": row.exit_reason,
                    "net_pnl": str(row.net_pnl),
                    "return_pct": row.return_pct,
                    "r_multiple": row.r_multiple,
                    "holding_sessions": row.holding_sessions,
                    "score_at_entry": row.score_at_entry,
                }
                for row in rows
            ],
        }

    @app.get("/sessions/{session_date}")
    def session_detail(
        session_date: dt.date,
        session: SessionDep,
        portfolio_id: Annotated[int, Query(ge=1)] = 1,
    ) -> dict[str, Any]:
        """What was decided on one session, and what cannot be explained about it.

        ``missing`` is the field that matters. A response with empty lists and
        no ``missing`` would mean a quiet session; a response with empty lists
        *and* ``missing`` means nobody wrote the record. Those are different
        operational facts and this endpoint refuses to conflate them.
        """
        chain = reconstruct(session, portfolio_id=portfolio_id, session_date=session_date)
        fills = _fills_for(session, [row.id for row in chain.orders])
        refusals = [
            refusal
            for entry in chain.journal
            if isinstance(entry, JournalEntry)
            for refusal in _refusals_in(entry.context)
        ]
        ids = {int(row.instrument_id) for row in chain.scores}
        ids |= {int(row.instrument_id) for row in chain.orders}
        ids |= {int(refusal["instrument_id"]) for refusal in refusals}
        names = _tickers_for(session, sorted(ids))
        names |= _corpus_names(
            session, corpus_factory, {key: session_date for key in ids if key not in names}
        )
        return {
            "session_date": session_date.isoformat(),
            "portfolio_id": portfolio_id,
            "walkable_end_to_end": chain.complete,
            "missing": list(chain.missing),
            "scores": [
                {
                    "instrument_id": row.instrument_id,
                    "ticker": names.get(int(row.instrument_id)),
                    "direction": row.direction,
                    "total": row.total,
                    # The breakdown, always. A score without it is the
                    # rationalisation `OpportunityScore.reconciles` exists to
                    # prevent, and a UI given only the total would invent one.
                    "components": row.components,
                    "rank": row.rank,
                }
                for row in chain.scores
            ],
            "orders": [
                {
                    "client_order_id": row.client_order_id,
                    "instrument_id": row.instrument_id,
                    "ticker": names.get(int(row.instrument_id)),
                    "side": row.side,
                    "quantity": str(row.quantity),
                    "status": row.status,
                    "intent": row.intent,
                    "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
                    # An order decided at one close fills at the *next* open,
                    # so `executions` below, which is this session's own, is
                    # empty for every session of every backtest. What became
                    # of the order is here, with the session it filled on.
                    "fills": fills.get(row.id, []),
                }
                for row in chain.orders
            ],
            # Who was refused and by what, read out of the journal's context.
            # The journal's sentence counts them ("2 candidate(s) refused by
            # risk") and names nobody.
            "refused": [
                {**refusal, "ticker": names.get(int(refusal["instrument_id"]))}
                for refusal in refusals
            ],
            "executions": [
                {
                    "order_id": row.order_id,
                    "instrument_id": row.instrument_id,
                    "quantity": str(row.quantity),
                    "price": str(row.price),
                    "commission": str(row.commission),
                    "slippage": str(row.slippage),
                    "venue": row.venue,
                }
                for row in chain.executions
            ],
            "journal": [
                {
                    "entry_type": entry.entry_type,
                    "summary": entry.summary,
                    "rationale": entry.rationale,
                    "context": entry.context,
                }
                for entry in chain.journal
                if isinstance(entry, JournalEntry)
            ],
        }

    @app.get("/instruments/{instrument_id}/panel")
    def instrument_panel(
        instrument_id: int,
        session: SessionDep,
        per_horizon: Annotated[int, Query(ge=1, le=100)] = 10,
    ) -> dict[str, Any]:
        """The per-ticker panel: one security, each horizon separately.

        The roadmap specifies *"one security, three independent conclusions --
        Day, Swing and Retirement -- each with its own supporting and
        contradicting factors"*, and that *"a stock may be attractive long-term
        and unattractive as a swing; that is information, not a
        contradiction"*. So the horizons are returned as **separate keys with
        separate score lists**, and nothing is computed across them.

        **Horizons with no record say so, and why.** Day cannot be scored at
        all: there is no `intraday-01` corpus, and scoring the Day mandate on
        Daily bars would collapse it into Swing — the one thing the
        three-horizon architecture exists to prevent. Retirement is simply
        unrun. Both are reported as absent with the reason, rather than as
        empty lists a reader would take for "nothing found".

        A `NULL` horizon is its own bucket, not folded into Swing: those are
        rows written before migration 0020 and nobody recorded what they were.
        **A record older than migration 0020 degrades rather than failing.**
        Selecting `mandate` against one raises `no such column` and the route
        answered 500, which reads to an operator as a broken service rather
        than as an older database. Every row is reported as `unrecorded`,
        which is what it is.
        """
        horizons_recorded = _records_horizons(session)
        columns = [
            OpportunityScore.session_date,
            OpportunityScore.direction,
            OpportunityScore.total,
            OpportunityScore.components,
        ]
        if horizons_recorded:
            columns += [OpportunityScore.mandate, OpportunityScore.timeframe]
        rows = session.execute(
            select(*columns)
            .where(OpportunityScore.instrument_id == instrument_id)
            .order_by(OpportunityScore.session_date.desc())
        ).all()
        by_horizon: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            key = (row.mandate or "unrecorded") if horizons_recorded else "unrecorded"
            bucket = by_horizon.setdefault(key, [])
            if len(bucket) < per_horizon:
                bucket.append(
                    {
                        "session_date": row.session_date.isoformat(),
                        "timeframe": row.timeframe if horizons_recorded else None,
                        "direction": row.direction,
                        "total": row.total,
                        "components": row.components,
                    }
                )
        absent = {
            name: reason
            for name, reason in (
                (
                    "day",
                    "no intraday corpus exists; scoring Day on Daily bars would "
                    "collapse it into Swing",
                ),
                ("retirement", "no run has produced Retirement-horizon scores"),
                ("swing", "no run has produced Swing-horizon scores for this security"),
            )
            if name not in by_horizon
        }
        return {
            "instrument_id": instrument_id,
            "horizons": by_horizon,
            # Reported as absent-with-a-reason rather than as empty lists. An
            # empty list reads as "looked and found nothing"; these were never
            # looked at, and for Day cannot be.
            "absent": absent,
            "note": (
                "each horizon is an independent conclusion. A security may be "
                "attractive at one and unattractive at another; that is "
                "information, not a contradiction, and no score is computed "
                "across horizons."
            ),
            "unrecorded_horizon_rows": len(by_horizon.get("unrecorded", [])),
            # Present only when it applies, so a current record carries no
            # explanation for a condition it does not have.
            "horizons_not_recorded": None if horizons_recorded else PRE_HORIZON_NOTE,
        }

    @app.get("/forward/health")
    def forward_health() -> dict[str, Any]:
        """The nightly capture agent's state, liveness first.

        Reads a **third** database. The forward record is the only
        live-updating data in the system and had no HTTP surface before
        2026-11-17, because `create_app` could open a record and a corpus and
        nothing else.
        """
        if forward_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no forward record is attached. The nightly capture writes a "
                    "different database from the decision record; start with "
                    "--forward to enable it"
                ),
            )
        forward = forward_factory()
        try:
            return forward_payload(forward)
        finally:
            forward.rollback()
            forward.close()

    @app.get("/securities")
    def securities(
        q: Annotated[str | None, Query(max_length=64)] = None,
        sort: Annotated[str, Query()] = "priced_rows",
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """A page of securities, read from the corpus's precomputed summary.

        **Never a live scan.** A corpus-wide count takes 2 minutes 31 seconds
        over 83.8M price rows, so a list cannot be served from one; the
        summary's build time travels with every response.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. The securities list reads research-01, "
                    "which is a different database from the decision record; start "
                    "with --corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return securities_payload(
                corpus,
                query=q,
                sort=sort if sort in SORTS else "priced_rows",
                limit=limit,
                offset=offset,
            )
        except OperationalError as missing:
            return {
                "available": False,
                "securities": [],
                "total": 0,
                "note": (
                    "this database is not a prepared research-01 corpus. "
                    f"Underlying error: {missing.orig}"
                ),
            }
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/search")
    def securities_search(
        q: Annotated[str, Query(min_length=1, max_length=64)],
        limit: Annotated[int, Query(ge=1, le=50)] = 12,
    ) -> dict[str, Any]:
        """Find a security by ticker or company name.

        **Declared before `/securities/{security_id}/valuation` on purpose.**
        FastAPI matches routes in order, and `search` would otherwise be tried
        as a `security_id` and rejected as an invalid integer.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail="no corpus is attached; start with --corpus to enable search",
            )
        corpus = corpus_factory()
        try:
            return {"query": q, "results": search_securities(corpus, q, limit)}
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/{security_id}/filings")
    def security_filings(security_id: int) -> dict[str, Any]:
        """What this issuer filed, and whether the record of it is complete.

        **Completeness is the question**, not the list. A filing record that
        ends years before the security stopped trading is a record that stops,
        not a company that stopped filing.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. Filings read research-01, which is a "
                    "different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return filings_payload(corpus, security_id)
        except OperationalError as missing:
            return {
                "security_id": security_id,
                "available": False,
                "note": (
                    "this database is not a prepared research-01 corpus. "
                    f"Underlying error: {missing.orig}"
                ),
            }
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/{security_id}/fundamentals")
    def security_fundamentals(security_id: int) -> dict[str, Any]:
        """The as-filed annual statement spine, first-filed values only.

        A later filing restating the same period is not shown: it was not
        knowable at the time, and acting on it is look-ahead.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. Fundamentals read research-01, which is "
                    "a different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return fundamentals_payload(corpus, security_id)
        except OperationalError as missing:
            return {
                "security_id": security_id,
                "available": False,
                "note": (
                    "this database is not a prepared research-01 corpus. "
                    f"Underlying error: {missing.orig}"
                ),
            }
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/{security_id}/prices")
    def security_prices(
        security_id: int,
        basis: Annotated[str, Query(pattern="^(raw|total)$")] = "raw",
        points: Annotated[int, Query(ge=20, le=MAX_POINTS)] = DEFAULT_POINTS,
        years: Annotated[int | None, Query(ge=1, le=50)] = None,
    ) -> dict[str, Any]:
        """One security's price history, on the basis the caller names.

        **Both bases are served and neither is the default answer to every
        question.** Raw is what the market printed and what a multiple needs;
        adjusted is comparable across time and is not point-in-time. The
        payload says which it is showing.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. Prices read research-01, which is a "
                    "different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return prices_payload(corpus, security_id, basis=basis, points=points, years=years)
        except OperationalError as missing:
            return {
                "security_id": security_id,
                "available": False,
                "note": (
                    "this database has no price views, so it is not a prepared "
                    f"research-01 corpus. Underlying error: {missing.orig}"
                ),
            }
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/{security_id}/provenance")
    def security_provenance(security_id: int) -> dict[str, Any]:
        """Where this security's facts came from, read from the corpus.

        The content that distinguishes `research-01` from a price feed: every
        ticker interval with the filing that evidenced it, every split the
        corpus had to settle, and what it withholds.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. Provenance reads research-01, which is "
                    "a different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return provenance_payload(corpus, security_id)
        except OperationalError as missing:
            # Same shape as the valuation route: a database with the tables
            # and no views is what you get by passing the record twice.
            return {
                "security_id": security_id,
                "available": False,
                "note": (
                    "this database has no `v_security_tickers` view, so it is not "
                    f"a prepared research-01 corpus. Underlying error: {missing.orig}"
                ),
            }
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/securities/{security_id}/valuation")
    def security_valuation(security_id: int) -> dict[str, Any]:
        """One security's valuation panel, read from the corpus.

        **Keyed on `security_id`, not `instrument_id`**, and the difference is
        not pedantry: instruments live in the decision record and securities
        live in `research-01`. They are separate id spaces, and a route that
        silently accepted one for the other would return another company's
        valuation --- a wrong answer that looks entirely right.

        **No verdict is returned.** ADR-0036: a multiple has no absolute
        meaning without growth and risk, valuation is horizon-dependent so one
        label across three horizons would be the universal buy/sell number the
        architecture exists to prevent, and none of the four fundamental
        signals measured on this corpus has passed.
        """
        if corpus_factory is None:
            # 501 rather than 404 or an empty body: the request is well formed
            # and the service is not configured to answer it. An empty panel
            # would read as "this company has no valuation", which is a claim
            # about the company rather than about this process.
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. Valuation reads research-01, which is "
                    "a different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            payload = valuation_payload(corpus, security_id)
        finally:
            corpus.rollback()
            corpus.close()
        return _with_price_age(payload, security_id, forward_factory)

    @app.get("/securities/{security_id}/industry")
    def security_industry(security_id: int) -> dict[str, Any]:
        """One stock beside the other companies in its SEC industry.

        Read from the table ``tradeit corpus build-industry`` prepares, so a
        page costs one query however large the industry. **No verdict**, as
        for valuation (ADR-0036): where the stock sits among its peers on each
        measure, the median it sits against, and every company that could not
        be measured counted rather than dropped.
        """
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. The industry comparison reads research-01; "
                    "start with --corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return industry_comparison(corpus, security_id)
        finally:
            corpus.rollback()
            corpus.close()

    @app.get("/instruments/{instrument_id}/scores")
    def instrument_scores(
        instrument_id: int,
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        """One instrument's recorded scores, newest first.

        **Not a verdict, and deliberately not aggregated.** The roadmap forbids
        a global buy/sell number, so this returns the scores as recorded and
        computes nothing across them. A mean here would be exactly the single
        score the architecture exists to prevent.
        """
        rows = (
            session.execute(
                select(OpportunityScore)
                .options(load_only(*_score_columns()))
                .where(OpportunityScore.instrument_id == instrument_id)
                .order_by(OpportunityScore.session_date.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return {
            "instrument_id": instrument_id,
            "returned": len(rows),
            "scores": [
                {
                    "session_date": row.session_date.isoformat(),
                    "direction": row.direction,
                    "total": row.total,
                    "components": row.components,
                }
                for row in rows
            ],
            "note": (
                "scores as recorded, per session. No aggregate is computed: a "
                "single number across horizons is the thing the three-horizon "
                "architecture exists to prevent."
            ),
        }

    @app.get("/plan")
    def plan() -> dict[str, Any]:
        """What each declared portfolio should do, and what it refused.

        **The route this dashboard exists for.** Every route written before it
        answered "is this a great stock"; this one answers "is this a great
        trade for this portfolio right now", which is the only question that
        may authorise a trade.

        Needs the corpus, because a plan is made against prices, and the
        declaration, because nothing in this repository writes a portfolio row.
        Each is reported missing by name rather than producing an empty plan
        that would read as a portfolio with nothing to do.
        """
        declaration: Path | None = getattr(app.state, "declaration", None)
        if declaration is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no portfolio declaration. A plan needs holdings, and nothing in this "
                    "system writes a portfolios or positions row, so the operator declares "
                    "them: start with --declaration pointing at a JSON file "
                    "(docs/examples/portfolios.example.json)"
                ),
            )
        if corpus_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no corpus is attached. A plan is made against prices from research-01, "
                    "which is a different database from the decision record; start with "
                    "--corpus to enable it"
                ),
            )
        corpus = corpus_factory()
        try:
            return plan_payload(corpus, declaration)
        finally:
            corpus.rollback()
            corpus.close()

    @contextmanager
    def _paper_books() -> Iterator[tuple[Session, ...]]:
        """Every attached paper book, the swing one first. 501 when none is."""
        if paper_factory is None:
            raise HTTPException(
                status_code=501,
                detail="no paper book is attached; start with --paper",
            )
        books = tuple(factory() for factory in (paper_factory, *more_paper))
        try:
            yield books
        finally:
            for open_book in books:
                open_book.rollback()
                open_book.close()

    def _holding(books: Sequence[Session], portfolio: str | None) -> Session:
        """The book holding ``portfolio``, or the first when none is named.

        A name no book holds is a 404. Falling back to the first book would
        answer a question about one portfolio with another's record.
        """
        if portfolio is None:
            return books[0]
        for book in books:
            if book.execute(select(Portfolio.id).where(Portfolio.name == portfolio)).first():
                return book
        raise HTTPException(status_code=404, detail=f"no attached paper book holds {portfolio!r}")

    @app.get("/paper")
    def paper() -> dict[str, Any]:
        """The paper book as the nightly run left it: holdings, orders, equity.

        The home screen. Unlike ``/plan`` it reads a portfolio that was
        *recorded*, not one declared. Without ``--paper`` it says so by name
        rather than serving an empty book, which would read as a book that
        holds nothing.
        """
        if paper_factory is None:
            raise HTTPException(
                status_code=501,
                detail=(
                    "no paper book is attached. The nightly run records it at "
                    "TradeItData/out/paper_swing.sqlite; start with --paper pointing at it"
                ),
            )
        book = paper_factory()
        others = tuple(factory() for factory in more_paper)
        corpus = corpus_factory() if corpus_factory is not None else None
        forward = forward_factory() if forward_factory is not None else None
        try:
            return paper_payload(book, corpus=corpus, forward=forward, more=others)
        finally:
            for open_session in (book, *others, corpus, forward):
                if open_session is not None:
                    open_session.rollback()
                    open_session.close()

    @app.get("/strategies")
    def strategies_index() -> dict[str, Any]:
        """Every strategy the system defines: what it does, its stage, its evidence.

        Needs nothing attached: the definitions are code. With ``--paper`` it
        also says how far each paper book running a strategy has got.
        """
        builder = builder_payload(strategies, writable=strategies_writable, ledger=ledger)
        if paper_factory is None:
            return {**strategies_payload(), **builder}
        with _paper_books() as books:
            return {**strategies_payload(books), **builder}

    def _store() -> Path:
        if strategies is None or not strategies.is_dir():
            raise HTTPException(status_code=501, detail="no strategy store is attached")
        return strategies

    @app.post("/strategies/check")
    def strategies_check(body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """What saving a draft would produce: problems, the gate, what differs. Saves nothing."""
        return check_draft(_store(), body)

    @app.post("/strategies/drafts")
    def strategies_save(body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Save a draft as a new version at DRAFT. Never overwrites, never commits.

        403 unless the service was started with a writable store, which the
        dashboard command allows only on loopback.
        """
        store = _store()
        if not strategies_writable:
            raise HTTPException(
                status_code=403,
                detail=(
                    "drafts cannot be saved: the dashboard was started without "
                    "--strategies, or bound beyond this machine"
                ),
            )
        try:
            return save_version(store, body, now=dt.datetime.now(dt.UTC))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/strategies/compare")
    def strategies_compare(a: str, b: str) -> dict[str, Any]:
        """Two versions side by side, with no score and no winner."""
        return compare_versions(_store(), a, b)

    @app.get("/paper/opportunities")
    def paper_opportunities(session: dt.date | None = None) -> dict[str, Any]:
        """What each horizon's rule saw at a recorded close, and what it did.

        Read from what the nightly run recorded (``rule_observations``), never
        a fresh scan of the market. ``session`` picks any recorded close;
        without it, the last. Without ``--paper`` it is 501 by name.
        """
        corpus = corpus_factory() if corpus_factory is not None else None
        try:
            with _paper_books() as books:
                return {
                    **opportunities_payload(books[0], corpus=corpus, session=session),
                    # Not a row of `portfolios`: those are readings of every
                    # stock against a line, and a draw has neither.
                    "retirement": retirement_draws(books, corpus=corpus),
                }
        finally:
            if corpus is not None:
                corpus.rollback()
                corpus.close()

    @app.get("/paper/ask")
    def paper_ask(portfolio: str | None = None) -> dict[str, Any]:
        """The questions the paper book's record can answer, newest first.

        See ``tradeit.api.ask_route``: what happened, and every stock watched
        at the last close. Without ``--paper`` it is 501 by name.
        """
        corpus = corpus_factory() if corpus_factory is not None else None
        try:
            with _paper_books() as books:
                return {
                    **ask_index(_holding(books, portfolio), corpus=corpus, portfolio=portfolio),
                    # Every portfolio a question can be put to, each with its own record.
                    "portfolios": [
                        {"name": name, "title": identity.title if identity else None}
                        for each in books
                        for name in each.execute(
                            select(Portfolio.name).order_by(Portfolio.id)
                        ).scalars()
                        for identity in (book_identity(str(name)),)
                    ],
                }
        finally:
            if corpus is not None:
                corpus.rollback()
                corpus.close()

    @app.get("/paper/changes")
    def paper_changes(
        session: dt.date | None = None, portfolio: str | None = None
    ) -> dict[str, Any]:
        """What differed at one close (default: the last) from the close before.

        See ``tradeit.api.changes_route``. Every item names the rows it was
        read from; what the record cannot say is returned as ``unknown``.
        """
        corpus = corpus_factory() if corpus_factory is not None else None
        forward = forward_factory() if forward_factory is not None else None
        try:
            with _paper_books() as books:
                book = _holding(books, portfolio)
                query = select(Portfolio).order_by(Portfolio.id)
                if portfolio is not None:
                    query = query.where(Portfolio.name == portfolio)
                row = book.execute(query.limit(1)).scalar_one_or_none()
                if row is None:
                    return {"available": False, "note": "the paper book holds no portfolio"}
                return session_changes(book, row, session=session, corpus=corpus, forward=forward)
        finally:
            for open_session in (corpus, forward):
                if open_session is not None:
                    open_session.rollback()
                    open_session.close()

    @app.get("/paper/ask/answer")
    def paper_ask_answer(
        session: dt.date, instrument: int | None = None, portfolio: str | None = None
    ) -> dict[str, Any]:
        """The book's own account of one stock at one close, or of a session.

        Every sentence names the row it was read from; what the record cannot
        say is returned as ``unknown``, never filled in.
        """
        corpus = corpus_factory() if corpus_factory is not None else None
        try:
            with _paper_books() as books:
                return ask_answer(
                    _holding(books, portfolio),
                    session=session,
                    instrument_id=instrument,
                    corpus=corpus,
                    portfolio=portfolio,
                )
        finally:
            if corpus is not None:
                corpus.rollback()
                corpus.close()

    @app.get("/paper/securities/{security_id}")
    def paper_holding(security_id: int) -> dict[str, Any]:
        """What the paper book has done with one stock, and what each horizon says.

        Without ``--paper`` it is 501 and the page leaves the strip out with
        its reason, rather than showing a stock the book never touched.
        """
        corpus = corpus_factory() if corpus_factory is not None else None
        try:
            with _paper_books() as books:
                # Beside what each book did: what each horizon's rule says about
                # the stock, read from the same rows Opportunities shows.
                swing = stock_reading(books[0], instrument_id=security_id, corpus=corpus)
                read = [p["row"] is not None for p in swing["portfolios"] if p["observed"]]
                return {
                    **holding_payload(books[0], security_id),
                    "portfolios": [
                        held
                        for each in books
                        for held in holding_payload(each, security_id)["portfolios"]
                    ],
                    "horizons": swing,
                    "retirement": retirement_reading(
                        books, instrument_id=security_id, watched=any(read) if read else None
                    ),
                }
        finally:
            if corpus is not None:
                corpus.rollback()
                corpus.close()

    @app.get("/announcements/{security_id}")
    def announcements(security_id: int) -> dict[str, Any]:
        """What one company has told the SEC, as the nightly job recorded it.

        Reads the record and asks nobody: opening a page sends nothing off this
        machine. A stock the job does not watch says so rather than looking
        like a company with nothing to announce.
        """
        forward = forward_factory() if forward_factory is not None else None
        try:
            return stock_announcements(forward, security_id)
        finally:
            if forward is not None:
                forward.rollback()
                forward.close()

    def _phones(request: Request) -> PhoneBook:
        """The file of browsers, for a request that may use it.

        Adding a browser sends it this portfolio's summary every night, so it is
        worth more protection than a read. The page asking must be this service's
        own (``Origin``), under a name only this service has: a site elsewhere
        can point its own name at 127.0.0.1 and would then match itself.
        """
        if notifications is None:
            raise HTTPException(status_code=501, detail="notifications are not set up on this copy")
        origin = request.headers.get("origin")
        name = (request.url.hostname or "").lower()
        ours = name in ("localhost", "127.0.0.1") or name.endswith(".ts.net")
        if request.method != "GET" and (
            not ours or origin is None or urlsplit(origin).netloc != request.headers.get("host")
        ):
            raise HTTPException(status_code=403, detail="open TradeIt itself to change this")
        return PhoneBook(notifications)

    @app.get("/notifications")
    def notifications_state(request: Request) -> dict[str, Any]:
        """The key a browser needs to agree to be told, and how many have."""
        phones = _phones(request)
        return {"public_key": phones.public_key(), "devices": len(phones.devices())}

    @app.get("/notifications/sent")
    def notifications_sent(request: Request) -> dict[str, Any]:
        """The nightly notifications in full, newest first, as they were sent."""
        items, total = SentLog(_phones(request).path).newest(60)
        return {"items": items, "total": total}

    @app.post("/notifications/on")
    def notifications_on(
        request: Request, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Remember one browser and tell it so, which is also the test that it works.

        Not remembered when the first notification is refused: a switch that says
        on while nothing can arrive is the failure this replaced (an iMessage
        "accepted" for a phone that could never receive one, 2026-12-16).
        """
        phones = _phones(request)
        try:
            device = valid_subscription(body)
            phones.add(device)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        sent = notify(
            phones,
            "TradeIt notifications are on",
            "You'll get a summary here after each trading day.",
            only=device,
        )
        if not sent.accepted:
            phones.remove(device.endpoint)
            why = "; ".join(sent.failed) or "it no longer knows this browser"
            raise HTTPException(
                status_code=502,
                detail=f"the browser's notification service did not accept it: {why}",
            )
        return {"on": True}

    @app.post("/notifications/off")
    def notifications_off(
        request: Request, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Forget one browser."""
        _phones(request).remove(str(body.get("endpoint")))
        return {"on": False}

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> Response:
        """The part of the page the phone runs when a notification arrives.

        Served from the root because a browser lets a worker act only for the
        folder it came from, and never cached, so a fix reaches the phone.
        """
        built = STATIC_ROOT / "sw.js"
        if not built.is_file():
            raise HTTPException(status_code=404, detail="the page has not been built")
        return Response(
            built.read_text(encoding="utf-8"),
            media_type="text/javascript",
            headers={"cache-control": "no-store"},
        )

    # Mounted LAST, deliberately: a static mount matches greedily, and
    # mounting it before the routes above would have `/runs` serve a 404 from
    # the asset directory instead of JSON.
    assets = STATIC_ROOT / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    return app
