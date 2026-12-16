"""Whose silence it is: the company trading under the ticker when it stopped.

Shaped on NWE. The ticker passed to a new registrant when the company took a
holding company in 2023, so a lookup that ignored dates found two, gave neither,
and the report printed "unresolved" over a delisting whose Form 25 was already
in the index.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tradeit.cli_forward import _registrants_for, cmd_silences
from tradeit.storage.tables import Base, Issuer, IssuerIdentifier, Security, SymbolAlias

STOP = dt.date(2026, 11, 5)
LATEST = dt.date(2026, 11, 12)
NOW = dt.datetime(2026, 8, 14, tzinfo=dt.UTC)
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "edgar" / "form-idx-sample.idx"


def _holder(
    session: Session, ticker: str, cik: int, start: dt.date, end: dt.date | None = None
) -> None:
    """One company that held ``ticker`` from ``start`` until ``end``, exclusive."""
    issuer = Issuer(display_name=f"CIK {cik}", source="test")
    session.add(issuer)
    session.flush()
    session.add(
        IssuerIdentifier(
            issuer_id=issuer.issuer_id,
            namespace="sec_cik",
            value=str(cik),
            value_normalized=str(cik),
            role="primary",
            citation="test",
            source="test",
        )
    )
    security = Security(issuer_id=issuer.issuer_id, security_type="common_stock", source="test")
    session.add(security)
    session.flush()
    session.add(
        SymbolAlias(
            security_id=security.security_id,
            alias_kind="ticker",
            alias_value=ticker,
            valid_from=start,
            valid_to=end,
            knowledge_time=NOW,
            knowledge_source="sec_company_tickers",
            citation="snapshot",
            source="test",
        )
    )
    session.flush()


def test_an_earlier_user_of_the_ticker_does_not_hide_the_company(db_session: Session) -> None:
    """Mutant: ignore the dates, as the lookup did until 2026-12-16. Caught."""
    _holder(db_session, "NWE", 111, dt.date(1990, 1, 1), dt.date(2003, 1, 1))
    _holder(db_session, "NWE", 222, dt.date(2008, 1, 1))

    assert _registrants_for(db_session, {"NWE": STOP}, latest=LATEST)["NWE"].cik == 222


def test_the_day_asked_about_is_the_last_print_not_the_latest_session(db_session: Session) -> None:
    """A ticker given to somebody else after the stop is still the first one's silence.

    Mutant: resolve as of ``latest``. Caught -- the new holder's filings would
    be read as evidence about the company that left.
    """
    _holder(db_session, "NWE", 222, dt.date(2008, 1, 1), STOP + dt.timedelta(days=3))
    _holder(db_session, "NWE", 333, STOP + dt.timedelta(days=3))

    assert _registrants_for(db_session, {"NWE": STOP}, latest=LATEST)["NWE"].cik == 222


def test_two_holders_on_the_day_are_not_guessed_between(db_session: Session) -> None:
    _holder(db_session, "NWE", 222, dt.date(2008, 1, 1))
    _holder(db_session, "NWE", 333, dt.date(2009, 1, 1))

    found = _registrants_for(db_session, {"NWE": STOP}, latest=LATEST)["NWE"]

    assert found.cik is None
    assert found.reason == "ticker ambiguous"


def test_every_silent_symbol_gets_an_answer_whatever_day_it_stopped(db_session: Session) -> None:
    """Mutant: keep only the last day's symbols. Caught."""
    _holder(db_session, "AAA", 1, dt.date(2008, 1, 1))
    _holder(db_session, "BBB", 2, dt.date(2008, 1, 1))
    silent = {"AAA": STOP, "BBB": STOP - dt.timedelta(days=9), "NEVER": None}

    found = _registrants_for(db_session, silent, latest=LATEST)

    assert {symbol: one.cik for symbol, one in found.items()} == {"AAA": 1, "BBB": 2, "NEVER": None}


def _run(tmp_path: Path, holders: list[tuple[str, int, dt.date, dt.date | None]]) -> int:
    """The whole command, on a record in which ELME stopped and SPY did not."""
    corpus = create_engine(f"sqlite:///{tmp_path / 'corpus.sqlite'}", future=True)
    Base.metadata.create_all(corpus)
    with Session(corpus) as session:
        for holder in holders:
            _holder(session, *holder)
        session.commit()
    record = create_engine(f"sqlite:///{tmp_path / 'record.sqlite'}", future=True)
    Base.metadata.create_all(record)
    with record.begin() as connection:
        for symbol, day, rows in (
            ("ELME", STOP, 1),
            ("ELME", LATEST, 0),
            ("SPY", STOP, 1),
            ("SPY", LATEST, 1),
        ):
            connection.execute(
                text(
                    "insert into forward_observations "
                    "(symbol, session_date, asked_at, status, rows_returned) "
                    "values (:s, :d, :d, 'x', :r)"
                ),
                {"s": symbol, "d": day.isoformat(), "r": rows},
            )
    # Today's quarter, so the index is found whatever day the suite runs on.
    today = dt.datetime.now(dt.UTC).date()
    quarter = tmp_path / "index" / str(today.year) / f"QTR{(today.month - 1) // 3 + 1}"
    quarter.mkdir(parents=True)
    (quarter / "form.idx").write_bytes(FIXTURE.read_bytes())
    return cmd_silences(
        argparse.Namespace(
            record=str(tmp_path / "record.sqlite"),
            corpus=str(tmp_path / "corpus.sqlite"),
            index_root=str(tmp_path / "index"),
            max_index_age=7,
        )
    )


def test_the_report_finds_the_exit_behind_a_reused_ticker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    earlier = ("ELME", 111, dt.date(1990, 1, 1), dt.date(2003, 1, 1))
    assert _run(tmp_path, [earlier, ("ELME", 104894, dt.date(2008, 1, 1), None)]) == 0

    out = capsys.readouterr().out
    assert "exit_corroborated" in out
    assert "no CIK" not in out


def test_the_report_says_why_it_cannot_name_the_company(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ "Nobody held it" and "two companies did" send a person to different places."""
    assert _run(tmp_path, [("ELME", 111, dt.date(1990, 1, 1), dt.date(2003, 1, 1))]) == 0

    out = capsys.readouterr().out
    assert "unresolved" in out
    assert f"on {STOP}: ticker no_holder_at_date" in out
