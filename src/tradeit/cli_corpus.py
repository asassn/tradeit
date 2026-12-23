"""``tradeit corpus ...`` -- maintain the corpus's derived conveniences.

Four prepared tables: the summary that the views listing securities read
(``build-summary``), each priced stock's figures for the comparison with its
industry (``build-industry``), which reads the first, and the name each issuer
files under now (``build-names``), read from the EDGAR full-index, and where
each company is incorporated (``build-domicile``), which decides whether its
share count is used. All are here
rather than in `cli_data` because they operate on a prepared corpus rather than
on an import, and because they **write** -- which is worth having its own
command name rather than hiding inside a flag.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tradeit.research01.covers import build_covers, fetch_covers, latest_annuals
from tradeit.research01.domicile import build_domicile
from tradeit.research01.industry import build_industry
from tradeit.research01.names import build_names
from tradeit.research01.readmodel import build_summary, summary_state

__all__ = ["add_corpus_commands"]

DEFAULT_CORPUS = Path("research01.sqlite")

#: The full-index the nightly capture keeps current; same path as
#: `cli_forward.DEFAULT_INDEX_ROOT`, not imported from there so that this
#: module does not pull in the capture's dependencies.
DEFAULT_INDEX_ROOT = Path("/Users/ericsasson/Documents/TradeItData/edgar/full-index")

#: The SEC's quarterly financial statement data sets, one ZIP per quarter.
DEFAULT_FSDS_ROOT = Path("/Users/ericsasson/Documents/TradeItData/edgar/fsds")

#: Annual report cover pages fetched by `fetch-covers`, kept as evidence.
DEFAULT_COVERS_ROOT = Path("/Users/ericsasson/Documents/TradeItData/edgar/covers")


def _url(path: Path) -> str:
    """Resolve before formatting: `sqlite:///` with a relative path is relative
    to the working directory and `sqlite:////` is relative to the filesystem
    root, and the error when it is wrong never names the path it tried."""
    return f"sqlite:///{path.expanduser().resolve()}"


def cmd_build_summary(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:
        # **Flushed.** `print` buffers when stdout is not a terminal, so a
        # rebuild that takes minutes showed nothing at all until it finished
        # -- progress nobody sees is not progress, and the operator cannot
        # tell a slow step from a hung one.
        def say(line: str) -> None:
            print(line, flush=True)

        say(f"rebuilding the summary in {corpus.name} -- this takes minutes")
        report = build_summary(session, progress=say)
        say("\n" + report.describe())
    return 0


def cmd_build_industry(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:

        def say(line: str) -> None:
            print(line, flush=True)

        say(f"preparing the industry comparison in {corpus.name} -- this takes minutes")
        try:
            report = build_industry(session, progress=say, limit=args.limit)
        except RuntimeError as refused:
            print(str(refused), file=sys.stderr)
            return 2
        say("\n" + report.describe())
    return 0


def cmd_build_names(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus)
    index_root = Path(args.index_root).expanduser()
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    if not index_root.is_dir():
        print(f"no EDGAR full-index at {index_root}", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:

        def say(line: str) -> None:
            print(line, flush=True)

        say(f"reading current company names from {index_root} into {corpus.name}")
        report = build_names(session, index_root, progress=say)
        say("\n" + report.describe())
    return 0


def cmd_build_domicile(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus)
    fsds_root = Path(args.fsds_root).expanduser()
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    if not fsds_root.is_dir():
        print(f"no financial statement data sets at {fsds_root}", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:

        def say(line: str) -> None:
            print(line, flush=True)

        say(f"reading where each company is incorporated from {fsds_root} into {corpus.name}")
        report = build_domicile(session, fsds_root, progress=say)
        say("\n" + report.describe())
        covers = build_covers(session, Path(args.covers_root).expanduser())
        say(covers.describe())
        say("rebuild the industry comparison next: `tradeit corpus build-industry`")
    return 0


def cmd_fetch_covers(args: argparse.Namespace) -> int:
    """Fetch the cover of each withheld company's latest annual report.

    The companies are those whose figures per share the industry table
    withholds, so it must be built first; the reports are found in the local
    full-index, so each company costs one request.
    """
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    agent = os.environ.get("EDGAR_USER_AGENT", "")
    if not agent.strip():
        print("no EDGAR_USER_AGENT, so the SEC is not asked", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:
        rows = session.execute(
            text(
                "select distinct ii.value_normalized, s.as_of from security_industry_summary s "
                "join issuer_identifiers ii on ii.issuer_id = s.issuer_id "
                "and ii.namespace = 'sec_cik' where s.share_count_doubt is not null"
            )
        ).all()
    if not rows:
        print("no withheld companies; build-domicile and build-industry first", file=sys.stderr)
        return 2
    before = dt.date.fromisoformat(str(rows[0][1]))
    ciks = sorted({int(cik) for cik, _ in rows})
    print(f"{len(ciks):,} companies withheld on {before}; finding their annual reports", flush=True)
    annuals = latest_annuals(Path(args.index_root).expanduser(), ciks, before)
    covers_root = Path(args.covers_root).expanduser()
    report = fetch_covers(
        annuals.values(), covers_root, user_agent=agent, progress=lambda m: print(m, flush=True)
    )
    report.no_annual = len(ciks) - len(annuals)
    print(report.describe(), flush=True)
    print("then: `tradeit corpus build-domicile`, then `tradeit corpus build-industry`")
    return 0


def cmd_summary_state(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"no corpus at {corpus.expanduser().resolve()}", file=sys.stderr)
        return 2
    factory = sessionmaker(bind=create_engine(_url(corpus), future=True), future=True)
    with factory() as session:
        for key, value in summary_state(session).items():
            print(f"{key:<12}: {value}")
    return 0


def add_corpus_commands(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    corpus = sub.add_parser("corpus", help="maintain the research corpus")
    inner = corpus.add_subparsers(dest="corpus_command", required=True)

    build = inner.add_parser(
        "build-summary",
        help="rebuild the per-security summary the listing views read",
    )
    build.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to read")
    build.set_defaults(func=cmd_build_summary)

    industry = inner.add_parser(
        "build-industry",
        help="prepare each priced stock's figures for the comparison with its industry",
    )
    industry.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to read")
    industry.add_argument(
        "--limit", type=int, default=None, help="prepare only this many stocks, to time a build"
    )
    industry.set_defaults(func=cmd_build_industry)

    names = inner.add_parser(
        "build-names",
        help="record the name each company files under now, from the EDGAR full-index",
    )
    names.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to write")
    names.add_argument(
        "--index-root", default=str(DEFAULT_INDEX_ROOT), help="the EDGAR full-index folder"
    )
    names.set_defaults(func=cmd_build_names)

    domicile = inner.add_parser(
        "build-domicile",
        help="record where each company is incorporated, which decides whether its share "
        "count is used",
    )
    domicile.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to write")
    domicile.add_argument(
        "--fsds-root",
        default=str(DEFAULT_FSDS_ROOT),
        help="the folder of quarterly financial statement data set ZIPs",
    )
    domicile.add_argument(
        "--covers-root",
        default=str(DEFAULT_COVERS_ROOT),
        help="the folder of annual report covers fetched by fetch-covers",
    )
    domicile.set_defaults(func=cmd_build_domicile)

    covers = inner.add_parser(
        "fetch-covers",
        help="fetch the cover page of each withheld company's latest annual report from the SEC",
    )
    covers.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to read")
    covers.add_argument(
        "--index-root", default=str(DEFAULT_INDEX_ROOT), help="the EDGAR full-index folder"
    )
    covers.add_argument(
        "--covers-root", default=str(DEFAULT_COVERS_ROOT), help="where the covers are kept"
    )
    covers.set_defaults(func=cmd_fetch_covers)

    state = inner.add_parser("summary-state", help="whether the summary exists, and how old it is")
    state.add_argument("--corpus", default=str(DEFAULT_CORPUS), help="the corpus to read")
    state.set_defaults(func=cmd_summary_state)
