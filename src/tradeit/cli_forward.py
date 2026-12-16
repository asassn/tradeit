"""``tradeit forward ...`` -- questions put to the forward record.

A command group rather than one flat command, deliberately. The forward record
has more questions queued against it than this one -- revisions, session
coverage -- and renaming a flat ``forward-discontinuities`` later is churn for
no gain. Where `cli_status.py` reports the whole system and computes nothing,
this reads one record and answers one question about it.

**The library function is the primary and this is a thin wrapper.** The nightly
job in `ops/forward_daily.py` calls
:func:`~tradeit.forward.discontinuity.scan_record` directly, because routing an
unattended job through argparse to get a string back would make the one piece of
Python nobody watches run depend on a CLI surface.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.forward.announcements import (
    Watched,
    capture_announcements,
    fetch_submissions,
    resolve_watched,
)
from tradeit.forward.discontinuity import DISCONTINUITY_RATIO, scan_record
from tradeit.forward.renames import (
    TickerChange,
    TickerChangeRefused,
    admitted_renames,
    load_changes,
)
from tradeit.forward.sessions import market_today
from tradeit.forward.silence import classify_silences, explained_by_renames, load_index_filings
from tradeit.storage.session import install_sqlite_busy_timeout
from tradeit.storage.tables import AnnouncementCheck, CompanyAnnouncement

__all__ = ["add_forward_commands"]

#: Where the unattended capture writes. Named here so the command works with no
#: arguments, which is the difference between a diagnostic that gets run and one
#: that does not.
DEFAULT_RECORD = Path("/Users/ericsasson/Documents/TradeItData/out/forward.sqlite")


def _sqlite_url(path: Path) -> str:
    """An absolute ``sqlite://`` URL for a local file.

    **Resolved first, and that is the whole point.** ``sqlite:///`` plus a
    relative path is read relative to the process's working directory, and
    ``sqlite:////`` plus one is read from the filesystem root -- so
    ``sqlite:////research01.sqlite`` looks for ``/research01.sqlite`` and fails
    with "unable to open database file", an error that never mentions the path
    it actually tried. That has cost this project time once already; the default
    corpus argument is a relative name, so it would have cost it again.
    """
    return f"sqlite:///{path.expanduser().resolve()}"


def cmd_discontinuities(args: argparse.Namespace) -> int:
    record = Path(args.record)
    if not record.exists():
        print(f"no record at {record}")
        return 2
    try:
        ratio = Decimal(str(args.ratio))
    except InvalidOperation:
        print(f"--ratio must be a number, not {args.ratio!r}")
        return 2
    if ratio <= 1:
        # A threshold of 1 or less flags every pair, which is not a lower
        # sensitivity but a different and useless report.
        print("--ratio must exceed 1; a direction-free ratio of 1 is no move at all")
        return 2

    engine = create_engine(_sqlite_url(record), future=True)
    with sessionmaker(bind=engine, future=True)() as session:
        scan = scan_record(session, ratio=ratio)
    print(scan.describe())
    if ratio != DISCONTINUITY_RATIO:
        print(
            f"\n  note: run at {ratio}x rather than the derived {DISCONTINUITY_RATIO}x. "
            "See tradeit.forward.discontinuity for the derivation; a threshold moved "
            "to quiet a flag is not a measurement."
        )
    # **Zero even when it finds something.** This reports; it does not gate. A
    # non-zero exit would make the nightly job fail on a true finding, and a job
    # that fails on a correct observation gets its reporting switched off.
    return 0


def cmd_announcements(args: argparse.Namespace) -> int:
    """Ask the SEC about every watched company and keep what is new.

    The one command in this group that writes, and the one that leaves this
    machine: it sends each company's SEC number, and the contact line the SEC
    asks automated clients for, and nothing else. Approved by the owner
    2026-12-15.
    """
    record, corpus_path = Path(args.record), Path(args.corpus)
    for what, path in (("record", record), ("corpus", corpus_path)):
        if not path.exists():
            # Not created. A mistyped record would start a second one, and the
            # dashboard would go on reading the first.
            print(f"no {what} at {path}")
            return 2
    symbols: list[str] = []
    for name in args.universe:
        found = Path(name).read_text(encoding="utf-8").split(",")
        symbols += [t.strip().upper() for t in found if t.strip()]
    symbols = list(dict.fromkeys(symbols))

    corpus_engine = create_engine(_sqlite_url(corpus_path), future=True)
    with sessionmaker(bind=corpus_engine, future=True)() as corpus:
        watched = resolve_watched(corpus, symbols, as_of=market_today())
    if args.dry_run:
        known = [w for w in watched if w.cik is not None]
        print(f"would ask the SEC about {len(known)} of {len(watched)} companies")
        for company in watched:
            if company.cik is None:
                print(f"  not asked {company.symbol}: {company.reason}")
        return 0

    agent = os.environ.get("EDGAR_USER_AGENT", "")
    if not agent.strip():
        print("no EDGAR_USER_AGENT, so the SEC is not asked and nothing is recorded")
        return 2
    engine = install_sqlite_busy_timeout(create_engine(_sqlite_url(record), future=True))
    # A record written before 2026-12-16 has neither table.
    for table in (CompanyAnnouncement.__table__, AnnouncementCheck.__table__):
        table.create(engine, checkfirst=True)  # type: ignore[attr-defined]
    with sessionmaker(bind=engine, future=True)() as session:
        report = capture_announcements(
            session,
            watched,
            fetch=lambda cik: fetch_submissions(cik, user_agent=agent),
            asked_at=dt.datetime.now(dt.UTC),
        )
    print(report.describe())
    return 0


def add_forward_commands(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    forward = sub.add_parser("forward", help="read the forward record")
    inner = forward.add_subparsers(dest="forward_command", required=True)

    scan = inner.add_parser(
        "discontinuities",
        help="report single-session moves too large to be trading (report only)",
    )
    scan.add_argument(
        "--record",
        default=str(DEFAULT_RECORD),
        help="the forward record to read (default: the unattended capture's)",
    )
    scan.add_argument(
        "--ratio",
        default=str(DISCONTINUITY_RATIO),
        help=(
            "direction-free threshold; a price at least this multiple up or down "
            "between consecutive sessions. The default is derived from the record "
            "and should not be moved to silence a flag."
        ),
    )
    scan.set_defaults(func=cmd_discontinuities)

    silences = inner.add_parser(
        "silences",
        help="say whether each silent symbol really stopped trading (report only)",
    )
    silences.add_argument("--record", default=str(DEFAULT_RECORD), help="the forward record")
    silences.add_argument(
        "--corpus",
        default=str(DEFAULT_CORPUS),
        help="read only, and only to resolve a symbol to its issuer's CIK",
    )
    silences.add_argument(
        "--index-root",
        default=str(DEFAULT_INDEX_ROOT),
        help="directory of <year>/QTR<n>/form.idx",
    )
    silences.add_argument(
        "--max-index-age",
        type=int,
        default=14,
        help=(
            "days before the filing index is called stale in the report. It is "
            "reported every run regardless; this only decides whether it is flagged."
        ),
    )
    silences.set_defaults(func=cmd_silences)

    announcements = inner.add_parser(
        "announcements",
        help="ask the SEC what each watched company has announced, and record it",
    )
    announcements.add_argument("--record", default=str(DEFAULT_RECORD), help="the forward record")
    announcements.add_argument(
        "--corpus",
        default=str(DEFAULT_CORPUS),
        help="read only, and only to resolve a ticker to its SEC registrant",
    )
    announcements.add_argument(
        "--universe",
        action="append",
        required=True,
        help="repeatable: a file of comma-separated tickers (ops/forward_universe*.txt)",
    )
    announcements.add_argument(
        "--dry-run",
        action="store_true",
        help="resolve every company and say who would be asked; ask and write nothing",
    )
    announcements.set_defaults(func=cmd_announcements)


#: Where the EDGAR full-index lives. Named here for the same reason as
#: `DEFAULT_RECORD`: a diagnostic that needs arguments is a diagnostic nobody
#: runs, and this one went three months without being run at all.
DEFAULT_INDEX_ROOT = Path("/Users/ericsasson/Documents/TradeItData/edgar/full-index")
DEFAULT_CORPUS = Path("research01.sqlite")

#: How far back to read the filing index. Must cover `RENAME_WINDOW_DAYS` plus
#: the exit window, with room for a silence that is itself weeks old.
SILENCE_LOOKBACK_DAYS = 260


def _last_prints(session: Session) -> tuple[dt.date | None, dict[str, dt.date | None]]:
    """``(latest session asked about, each symbol's last print or None)``."""
    latest = session.execute(text("select max(session_date) from forward_observations")).scalar()
    if latest is None:
        return None, {}
    rows = session.execute(
        text(
            "select symbol, max(case when rows_returned > 0 then session_date end) "
            "from forward_observations group by symbol"
        )
    ).all()
    out: dict[str, dt.date | None] = {}
    for symbol, last_print in rows:
        out[str(symbol)] = dt.date.fromisoformat(str(last_print)[:10]) if last_print else None
    return dt.date.fromisoformat(str(latest)[:10]), out


def _silent_symbols(session: Session) -> dict[str, dt.date | None]:
    """Symbols that did not print on the latest session the record asked about.

    **A symbol that never printed is included**, with ``None``. It is a
    different question -- it was dead before the universe was written rather
    than dying in front of us -- and `classify_silence` says so rather than
    inventing a stop date for it.
    """
    latest, prints = _last_prints(session)
    if latest is None:
        return {}
    return {sym: last for sym, last in prints.items() if last is None or last < latest}


def _recorded_renames(
    corpus: Session, changes: Iterable[TickerChange] | None = None
) -> tuple[list[tuple[str, str, dt.date]], list[str]]:
    """``(admitted renames as (old, new, effective), lines to print about refusals)``.

    The same evidence file and the same corpus checks the capture and the paper
    book use (`tradeit.forward.renames`), so the report cannot close a silence
    on a rename the book itself would refuse. **A file that will not load closes
    nothing**: every silence then reaches the classifier exactly as before.
    """
    try:
        loaded = tuple(load_changes() if changes is None else changes)
    except (TickerChangeRefused, OSError, ValueError, KeyError) as exc:
        return [], [f"recorded renames not read, so none closes a silence: {exc}"]
    _, refused = admitted_renames(corpus, loaded)
    admitted = [
        (c.old_ticker, c.new_ticker, c.effective)
        for c in loaded
        if f"{c.old_ticker}->{c.new_ticker}" not in refused
    ]
    return admitted, [f"rename refused, it closes nothing: {k}: {v}" for k, v in refused.items()]


def _registrants_for(
    corpus: Session, silent: Mapping[str, dt.date | None], *, latest: dt.date
) -> dict[str, Watched]:
    """The SEC registrant behind each silent symbol **on the day it last printed**.

    Read from the corpus because that is where identity lives; the forward
    record deliberately holds no issuers, so that forward data cannot start a
    second, parallel universe of identifiers.

    The day is the last print, not today. A ticker can be closed, or handed to
    another company, once its holder has left the exchange, and the silence
    belongs to whoever was trading when it began. A symbol that never printed
    has no such day, so it is asked about as of ``latest``.

    Until 2026-12-16 this ignored dates and answered ``None`` for any ticker a
    second registrant had ever held: 46 of the 198 symbols on the record, NWE
    among them while it was silent. Measured that day, the dated lookup agrees with
    every answer the old one gave and leaves two unanswered, both dead before the
    record began.

    A symbol it cannot settle carries no CIK and a reason. A guessed one would
    attach one company's filings to another's silence, which is the worst
    possible failure for a check whose whole job is identity.
    """
    by_day: dict[dt.date, list[str]] = {}
    for symbol, stop in silent.items():
        by_day.setdefault(stop or latest, []).append(symbol)
    return {
        found.symbol: found
        for day, symbols in by_day.items()
        for found in resolve_watched(corpus, symbols, as_of=day)
    }


def cmd_silences(args: argparse.Namespace) -> int:
    record = Path(args.record)
    if not record.exists():
        print(f"no record at {record}")
        return 2
    corpus_path = Path(args.corpus)
    if not corpus_path.exists():
        print(f"no corpus at {corpus_path}; it is where issuer identity lives")
        return 2

    engine = create_engine(_sqlite_url(record), future=True)
    with sessionmaker(bind=engine, future=True)() as session:
        silent = _silent_symbols(session)
        latest, last_prints = _last_prints(session)
    if latest is None or not silent:
        print("no silent symbols in the record")
        return 0

    corpus_engine = create_engine(_sqlite_url(corpus_path), future=True)
    with sessionmaker(bind=corpus_engine, future=True)() as corpus:
        renames, rename_notes = _recorded_renames(corpus)
        closed = explained_by_renames(silent, renames, last_prints)
        silent = {sym: stop for sym, stop in silent.items() if sym not in closed}
        registrants = _registrants_for(corpus, silent, latest=latest)

    # A rename a person already approved is reported in one line and leaves the
    # open list. Before 2026-12-08 MGPI stayed at the top of this report every
    # night after its rename to CASK was recorded, which is how a report teaches
    # its reader to skip the first line -- the line kept for the silence that
    # would corrupt the record.
    for note in rename_notes:
        print(note)
    for item in closed.values():
        print(item.describe())
    if not silent:
        print("no open silences: every silent symbol is a recorded rename")
        return 0

    # UTC rather than the local clock: the index's age is a property of the
    # archive, not of where the operator is sitting, and a naive `date.today()`
    # would report a different age either side of midnight local.
    today = dt.datetime.now(dt.UTC).date()
    filings, through = load_index_filings(
        Path(args.index_root),
        since=today - dt.timedelta(days=SILENCE_LOOKBACK_DAYS),
        until=today,
        ciks=[found.cik for found in registrants.values() if found.cik is not None],
    )

    # **Printed every run, not only when something fails.** The index was three
    # months stale on 2026-11-15 and nothing said so; every answer it gave was
    # confident and wrong-by-omission. An age printed nightly is the cheapest
    # possible guard against that recurring.
    if through is None:
        print(f"filing index at {args.index_root}: EMPTY -- no row was read at all")
    else:
        age = (today - through).days
        flag = "  <-- STALE, refresh it" if age > args.max_index_age else ""
        print(f"filing index reaches {through} ({age} day(s) old){flag}")

    findings = classify_silences(
        {sym: (registrants[sym].cik, stop) for sym, stop in silent.items()},
        filings,
        index_through=through,
    )
    print(f"\n{len(findings)} silent symbol(s), the ones that are not exits first:\n")
    for finding in findings:
        print(finding.describe())
        if finding.cik is None and finding.stop is not None:
            print(f"           on {finding.stop}: {registrants[finding.symbol].reason}")
        print()
    wrong = [f for f in findings if f.verdict.contradicts_an_exit]
    if wrong:
        print(
            f"{len(wrong)} silence(s) are NOT delistings: "
            f"{', '.join(f.symbol for f in wrong)}. Writing them into a corpus as "
            "survivorship exits would be a false delisting in the one record built "
            "not to have any. This reports; a person adjudicates."
        )
    # Zero regardless. See `cmd_discontinuities`: a job that goes red on a
    # correct observation is a job whose reporting gets switched off.
    return 0
