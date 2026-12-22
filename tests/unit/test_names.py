"""The name a security is shown under, read from the EDGAR full-index.

The invariants, each one a way the obvious rule was wrong:

- a company that still trades shows the name it files under **now**, not the
  one the corpus recorded years ago (Facebook, not Meta, was on the page);
- a company that stopped trading shows the name it had **while it traded**,
  not the shell it became afterwards (Hornbeck Offshore became "Hercules Sub
  LLC" on the day it was taken over);
- search finds a company by **any** name it ever filed under;
- an unreadable index file refuses, rather than leaving a stale name standing
  as though nothing had changed.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api.securities_route import securities_payload
from tradeit.api.valuation_route import identity_for, search_securities
from tradeit.errors import DataError
from tradeit.research01.names import (
    TABLE,
    Spell,
    build_names,
    earlier_name,
    names_ready,
    spells_from,
)
from tradeit.research01.readmodel import _CREATE as SUMMARY_CREATE
from tradeit.storage.tables import Base

HEADER = """Description:           Master Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    December 21, 2026
Comments:              webmaster@sec.gov

Form Type   Company Name                                   CIK         Date Filed  File Name
-----------------------------------------------------------------------------------------------
"""

TODAY = dt.date(2026, 12, 21)


def _quarter(root: Path, year: int, q: int, *rows: tuple[str, str, int, str]) -> None:
    body = "".join(
        f"{form:<12}{name:<47}{cik:<12}{day}  edgar/data/{cik}/0000{cik}-{n:02d}.txt\n"
        for n, (form, name, cik, day) in enumerate(rows)
    )
    folder = root / str(year) / f"QTR{q}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "form.idx").write_text(HEADER + body, encoding="latin-1")


@pytest.fixture
def corpus(tmp_path: Path) -> sessionmaker[Session]:
    engine = create_engine(f"sqlite:///{tmp_path / 'corpus.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(SUMMARY_CREATE))
        c.execute(
            text(
                "create view v_security_tickers as select a.security_id, "
                "s.issuer_id, a.alias_value as ticker, a.valid_from as first_day, "
                "case when a.valid_to is null then null "
                "     else date(a.valid_to, '-1 day') end as last_day, "
                "a.valid_to is null as is_current, a.knowledge_source as evidence, "
                "a.citation from symbol_aliases a join securities s "
                "on s.security_id = a.security_id where a.alias_kind = 'ticker'"
            )
        )
        # issuer, recorded name, CIK, ticker, ticker ends (exclusive), or None
        for iid, recorded, cik, ticker, ends in (
            (1, "FACEBOOK INC", 1326801, "META", None),
            (2, "HORNBECK OFFSHORE SERVICES INC /LA", 1131227, "HOS", "2020-07-29"),
            (3, "Apple Inc. (formerly Apple Computer, Inc.)", 320193, "AAPL", None),
        ):
            c.execute(
                text(
                    "insert into issuers (issuer_id, display_name, source) values (:i, :n, 'edgar')"
                ),
                {"i": iid, "n": recorded},
            )
            c.execute(
                text(
                    "insert into issuer_identifiers (issuer_id, namespace, value, "
                    "value_normalized, role, citation, source) "
                    "values (:i, 'sec_cik', :c, :c, 'primary', 'x', 't')"
                ),
                {"i": iid, "c": str(cik)},
            )
            c.execute(
                text(
                    "insert into securities (security_id, issuer_id, security_type, "
                    "currency, source) values (:i, :i, 'common', 'USD', 'edgar')"
                ),
                {"i": iid},
            )
            c.execute(
                text(
                    "insert into symbol_aliases (security_id, alias_kind, alias_value, "
                    "valid_from, valid_to, knowledge_time, knowledge_source, source) "
                    "values (:i, 'ticker', :t, '2000-01-01', :e, '2000-01-01', 'sec', 'sec')"
                ),
                {"i": iid, "t": ticker, "e": ends},
            )
            c.execute(
                text(
                    "insert into security_summary (security_id, ticker, issuer_name, "
                    "is_current, last_day, last_session, priced_rows, built_at) "
                    "values (:i, :t, :n, :cur, :last, :last_session, 10, :b)"
                ),
                {
                    "i": iid,
                    "t": ticker,
                    "n": recorded,
                    "cur": ends is None,
                    "last": None if ends is None else "2020-07-28",
                    # Its last price comes a week before the ticker interval
                    # ends, as Time Warner's did; the name is read before it.
                    "last_session": None if ends is None else "2020-07-21",
                    "b": dt.datetime.now(dt.UTC).isoformat(),
                },
            )
    return sessionmaker(bind=engine, future=True)


@pytest.fixture
def index_root(tmp_path: Path) -> Path:
    root = tmp_path / "full-index"
    _quarter(
        root,
        2020,
        3,
        ("10-Q", "HORNBECK OFFSHORE SERVICES INC /LA", 1131227, "2020-07-20"),
        # The takeover renames the registrant after its last price and before
        # its ticker interval ends.
        ("8-K", "Hercules Sub LLC", 1131227, "2020-07-24"),
        ("10-Q", "FACEBOOK INC", 1326801, "2020-07-31"),
        ("4", "Apple Inc.", 320193, "2020-08-01"),
        ("8-K", "NOT IN THE CORPUS INC", 999999, "2020-08-02"),
    )
    _quarter(
        root,
        2026,
        4,
        ("4", "Meta Platforms, Inc.", 1326801, "2026-12-21"),
        ("15-12G", "Hercules Sub LLC", 1131227, "2026-11-02"),
        ("4", "Apple Inc.", 320193, "2026-12-17"),
    )
    return root


def _build(corpus: sessionmaker[Session], root: Path) -> None:
    with corpus() as s:
        build_names(s, root, today=TODAY)


# -- the rules on their own ---------------------------------------------------


def _s(name: str, first: str, last: str) -> Spell:
    return Spell(name, dt.date.fromisoformat(first), dt.date.fromisoformat(last), 1, 1)


def test_a_name_that_comes_back_is_a_new_spell() -> None:
    spells = spells_from(
        [
            _s("B CORP", "2010-01-05", "2010-02-01"),
            _s("A CORP", "2000-01-05", "2000-03-01"),
            _s("A CORP", "2000-04-05", "2000-06-01"),
            _s("A CORP", "2020-01-05", "2020-01-06"),
        ]
    )
    assert [(s.name, s.first_filed.isoformat(), s.last_filed.isoformat()) for s in spells] == [
        ("A CORP", "2000-01-05", "2000-06-01"),
        ("B CORP", "2010-01-05", "2010-02-01"),
        ("A CORP", "2020-01-05", "2020-01-06"),
    ]
    assert spells[0].filings == 2


def test_an_earlier_name_is_shown_only_when_it_says_something() -> None:
    assert earlier_name("Meta Platforms, Inc.", "FACEBOOK INC") == "FACEBOOK INC"
    # Same name written two ways.
    assert earlier_name("Alphabet Inc.", "ALPHABET INC.") is None
    # The recorded label already contains it.
    assert earlier_name("Apple Inc.", "Apple Inc. (formerly Apple Computer, Inc.)") is None
    assert earlier_name(None, "X") is None


# -- the build -----------------------------------------------------------------


def test_every_name_is_kept_verbatim_with_its_dates(
    corpus: sessionmaker[Session], index_root: Path
) -> None:
    with corpus() as s:
        report = build_names(s, index_root, today=TODAY)
        rows = s.execute(
            text(f"select issuer_id, name, first_filed, last_filed from {TABLE} order by 1, 3")
        ).all()
    assert [tuple(r) for r in rows] == [
        (1, "FACEBOOK INC", "2020-07-31", "2020-07-31"),
        (1, "Meta Platforms, Inc.", "2026-12-21", "2026-12-21"),
        (2, "HORNBECK OFFSHORE SERVICES INC /LA", "2020-07-20", "2020-07-20"),
        (2, "Hercules Sub LLC", "2020-07-24", "2026-11-02"),
        (3, "Apple Inc.", "2020-08-01", "2026-12-17"),
    ]
    assert report.named == 3
    # Facebook and Hornbeck; Apple's recorded label already contains its name.
    assert report.renamed == 2
    assert report.newest_quarter == "2026-QTR4"
    # A gap behind the newest quarter is a coverage fact and is reported.
    assert "2021-QTR1" in report.missing_quarters


def test_an_unreadable_quarter_refuses_rather_than_reporting_no_rows(
    corpus: sessionmaker[Session], index_root: Path
) -> None:
    folder = index_root / "2024" / "QTR1"
    folder.mkdir(parents=True)
    # A real header over rows in a layout it does not describe: the parser's
    # own guard, which this build must not swallow.
    (folder / "form.idx").write_text(HEADER + "garbled|row|1|x\n" * 50, encoding="latin-1")
    with corpus() as s, pytest.raises(DataError):
        build_names(s, index_root, today=TODAY)


# -- what the pages show -------------------------------------------------------


def test_a_company_that_still_trades_shows_its_name_today(
    corpus: sessionmaker[Session], index_root: Path
) -> None:
    _build(corpus, index_root)
    with corpus() as s:
        who = identity_for(s, 1)
    assert who is not None
    assert who["name"] == "Meta Platforms, Inc."
    assert who["earlier_name"] == "FACEBOOK INC"


def test_a_company_that_stopped_shows_the_name_it_traded_under(
    corpus: sessionmaker[Session], index_root: Path
) -> None:
    """Not the shell it became on its last day, which is its newest name."""
    _build(corpus, index_root)
    with corpus() as s:
        who = identity_for(s, 2)
        listed = {r["ticker"]: r["name"] for r in securities_payload(s)["securities"]}
    assert who is not None
    assert who["name"] == "HORNBECK OFFSHORE SERVICES INC /LA"
    assert who["earlier_name"] is None
    assert listed["HOS"] == "HORNBECK OFFSHORE SERVICES INC /LA"
    assert listed["META"] == "Meta Platforms, Inc."


def test_search_finds_a_company_by_any_name_it_filed_under(
    corpus: sessionmaker[Session], index_root: Path
) -> None:
    _build(corpus, index_root)
    with corpus() as s:
        by_new = [r["ticker"] for r in search_securities(s, "meta plat")]
        by_old = [r["name"] for r in search_securities(s, "facebook")]
        listed = securities_payload(s, query="Meta")["securities"]
    assert by_new == ["META"]
    assert by_old == ["Meta Platforms, Inc."]
    assert [r["ticker"] for r in listed] == ["META"]


def test_without_the_table_the_recorded_name_stands(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        assert names_ready(s) is False
        who = identity_for(s, 1)
        listed = securities_payload(s, query="faceb")["securities"]
    assert who is not None
    assert who["name"] == "FACEBOOK INC"
    assert who["earlier_name"] is None
    assert [r["name"] for r in listed] == ["FACEBOOK INC"]
