"""What the nightly job keeps of the SEC's filing list, and what it refuses.

The feed below is the real one's shape, measured 2026-12-16 on Flowserve (CIK
30625): its times are UTC and its 7 December report was accepted at 16:11
Eastern, as the filing's own header says.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from tradeit.cli import build_parser
from tradeit.edgar.fetching import RateGate
from tradeit.forward.announcements import (
    AnnouncementReport,
    FeedRefused,
    SecRefusedUs,
    Watched,
    capture_announcements,
    parse_submissions,
    public_instant,
    resolve_watched,
)
from tradeit.storage.tables import AnnouncementCheck, Base, CompanyAnnouncement

ASKED = dt.datetime(2026, 12, 16, 3, 15, tzinfo=dt.UTC)
FLS = Watched("FLS", 1136, 30625)

ROW: dict[str, Any] = {
    "accessionNumber": "0001628280-26-077705",
    "filingDate": "2026-12-07",
    "reportDate": "2026-12-04",
    "acceptanceDateTime": "2026-12-07T21:11:10.000Z",
    "form": "8-K",
    "items": "5.02",
    "primaryDocument": "fls-20261204.htm",
}


def feed(
    *rows: dict[str, Any],
    cik: int = 30625,
    tickers: tuple[str, ...] = ("FLS",),
    older: bool = False,
) -> str:
    merged = [{**ROW, **row} for row in rows]
    return json.dumps(
        {
            "cik": f"{cik:010d}",
            "tickers": list(tickers),
            "filings": {
                "recent": {name: [row[name] for row in merged] for name in ROW},
                "files": [{"name": "older.json"}] if older else [],
            },
        }
    )


@pytest.fixture
def record() -> Iterator[Session]:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def run(
    record: Session,
    answer: Callable[[int], str],
    *watched: Watched,
    asked_at: dt.datetime = ASKED,
) -> AnnouncementReport:
    return capture_announcements(
        record, watched or (FLS,), fetch=answer, asked_at=asked_at, gate=RateGate(1e6)
    )


# --- when it was public ------------------------------------------------------


def test_the_feeds_time_is_read_as_utc() -> None:
    (filed,) = parse_submissions(feed({}), cik=30625).announcements
    assert filed.accepted_at == dt.datetime(2026, 12, 7, 21, 11, 10, tzinfo=dt.UTC)
    assert public_instant(filed, seen_at=ASKED) == (filed.accepted_at, "reported")


def test_a_time_without_a_zone_is_refused_rather_than_given_one() -> None:
    with pytest.raises(FeedRefused, match="time zone"):
        parse_submissions(feed({"acceptanceDateTime": "2026-12-07T21:11:10"}), cik=30625)


def test_an_evening_filing_was_not_public_until_the_next_morning() -> None:
    """Accepted 18:51 on the 7th and dated the 8th: nobody could read it that night.

    Taking the acceptance would let a later test act eleven hours early.
    """
    (filed,) = parse_submissions(
        feed({"filingDate": "2026-12-08", "acceptanceDateTime": "2026-12-07T23:51:00.000Z"}),
        cik=30625,
    ).announcements
    public_at, basis = public_instant(filed, seen_at=ASKED)
    assert public_at == dt.datetime(2026, 12, 8, 11, 0, tzinfo=dt.UTC)
    assert basis == "estimated"


def test_what_this_job_has_already_read_was_public_by_then() -> None:
    (filed,) = parse_submissions(
        feed({"filingDate": "2026-12-08", "acceptanceDateTime": "2026-12-07T23:51:00.000Z"}),
        cik=30625,
    ).announcements
    seen = dt.datetime(2026, 12, 8, 3, 15, tzinfo=dt.UTC)
    assert public_instant(filed, seen_at=seen) == (seen, "estimated")


# --- whose it is -------------------------------------------------------------


def test_a_feed_for_another_company_is_refused() -> None:
    with pytest.raises(FeedRefused, match="was sent CIK 999"):
        parse_submissions(feed({}, cik=999), cik=30625)


@pytest.mark.parametrize("body", ["<html>Your Request Originates from…</html>", "{}", "[]"])
def test_a_page_that_is_not_a_filing_list_is_refused(body: str) -> None:
    """The SEC's throttle page arrives with status 200."""
    with pytest.raises(FeedRefused, match="not a filing list"):
        parse_submissions(body, cik=30625)


def test_one_unreadable_row_refuses_the_feed_rather_than_vanishing() -> None:
    with pytest.raises(FeedRefused):
        parse_submissions(feed({}, {"filingDate": "soon"}), cik=30625)


def test_a_document_name_that_is_not_one_gives_no_link() -> None:
    """It ends up in an address a person will follow."""
    (filed,) = parse_submissions(feed({"primaryDocument": "../../x"}), cik=30625).announcements
    assert filed.document is None


def test_the_company_is_whoever_holds_the_ticker_today(tmp_path: Path) -> None:
    """A reused ticker: the undated lookup finds two companies and gives up."""
    engine = create_engine(f"sqlite:///{tmp_path / 'corpus.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as corpus:
        for issuer, cik in ((1, 111), (2, 222)):
            corpus.execute(
                text("insert into issuers (issuer_id, display_name, source) values (:i, 'x', 't')"),
                {"i": issuer},
            )
            corpus.execute(
                text(
                    "insert into securities (security_id, issuer_id, security_type, currency, "
                    "identity_evidence, source) values (:i, :i, 'common', 'USD', 'x', 't')"
                ),
                {"i": issuer * 10} | {"i": issuer},
            )
            corpus.execute(
                text(
                    "insert into issuer_identifiers (issuer_id, namespace, value, "
                    "value_normalized, role, citation, source) "
                    "values (:i, 'sec_cik', :c, :c, 'primary', 'x', 't')"
                ),
                {"i": issuer, "c": str(cik)},
            )
        for security, start, end in ((1, "1990-01-01", "2005-01-01"), (2, "2010-01-01", None)):
            corpus.execute(
                text(
                    "insert into symbol_aliases (security_id, alias_kind, alias_value, "
                    "valid_from, valid_to, knowledge_time, knowledge_source, citation, source) "
                    "values (:s, 'ticker', 'ACME', :f, :t, '2020-01-01', 'reported', 'x', 't')"
                ),
                {"s": security, "f": start, "t": end},
            )
        day = dt.date(2026, 12, 15)
        assert resolve_watched(corpus, ["ACME"], as_of=day) == [Watched("ACME", 2, 222)]
        (gone,) = resolve_watched(corpus, ["NOPE"], as_of=day)
        assert gone.cik is None
        assert gone.reason == "ticker no_holder_at_date"


# --- what is kept ------------------------------------------------------------


def test_only_announcements_are_kept_and_verbatim(record: Session) -> None:
    body = feed(
        {"form": "4", "accessionNumber": "0000000000-26-000001"},
        {"form": "10-Q", "accessionNumber": "0000000000-26-000002"},
        {"form": "8-K/A", "items": "5.02,9.01", "accessionNumber": "0000000000-26-000003"},
        {"form": "6-K", "items": "", "accessionNumber": "0000000000-26-000004"},
    )
    run(record, lambda _: body)
    rows = record.execute(select(CompanyAnnouncement).order_by(CompanyAnnouncement.id)).scalars()
    assert [(r.form_type, r.items) for r in rows] == [("8-K/A", "5.02,9.01"), ("6-K", None)]


def test_asking_twice_keeps_one_row_and_the_first_sighting(record: Session) -> None:
    run(record, lambda _: feed({}))
    again = run(record, lambda _: feed({}), asked_at=ASKED + dt.timedelta(days=1))
    (row,) = record.execute(select(CompanyAnnouncement)).scalars()
    assert row.first_seen_at.replace(tzinfo=dt.UTC) == ASKED
    assert again.new == []
    # Two nights asked, and both on the record.
    assert record.execute(select(AnnouncementCheck)).scalars().all().__len__() == 2


def test_more_than_a_year_back_is_left_where_it_is(record: Session) -> None:
    """Survivors only, and it can be fetched again on any day."""
    body = feed({}, {"filingDate": "2024-01-02", "accessionNumber": "0000000000-24-000001"})
    run(record, lambda _: body)
    assert record.execute(select(CompanyAnnouncement.accession)).scalars().all() == [
        ROW["accessionNumber"]
    ]


def test_the_check_says_how_far_back_it_could_see(record: Session) -> None:
    """A busy filer's first page can be shorter than a year."""
    run(record, lambda _: feed({}, older=True))
    (check,) = record.execute(select(AnnouncementCheck)).scalars()
    assert check.covers_from == dt.date(2026, 12, 7)


# --- whether anybody looked ----------------------------------------------------


def test_a_company_that_cannot_be_asked_about_still_has_a_row(record: Session) -> None:
    report = run(record, lambda _: feed({}), FLS, Watched("NOPE", None, None, "nobody holds it"))
    checks = record.execute(select(AnnouncementCheck)).scalars().all()
    assert {c.symbol: c.status for c in checks} == {"FLS": "ok", "NOPE": "unidentified"}
    assert "not asked NOPE: nobody holds it" in report.describe()


def test_one_failure_is_recorded_and_the_next_company_is_asked(record: Session) -> None:
    def answer(cik: int) -> str:
        if cik == 1:
            raise TimeoutError("slow")
        return feed({})

    run(record, answer, Watched("AAA", 5, 1), FLS)
    checks = record.execute(select(AnnouncementCheck)).scalars().all()
    assert {c.symbol: c.status for c in checks} == {"AAA": "failed", "FLS": "ok"}


def test_once_the_sec_refuses_this_address_nothing_more_is_sent(record: Session) -> None:
    asked: list[int] = []

    def refuse(cik: int) -> str:
        asked.append(cik)
        raise SecRefusedUs("sec.gov answered HTTP 429")

    run(record, refuse, Watched("AAA", 5, 1), Watched("BBB", 6, 2), FLS)
    assert asked == [1]
    checks = record.execute(select(AnnouncementCheck)).scalars().all()
    assert [c.status for c in checks] == ["failed"] * 3


def test_a_ticker_the_sec_no_longer_lists_is_reported(record: Session) -> None:
    """Accendra left the NYSE and trades over the counter as ACCH; the list says ACH."""
    report = run(record, lambda _: feed({}, tickers=("ACCH",)), Watched("ACH", 1, 30625))
    assert "the SEC lists ACH as ACCH" in report.describe()


# --- the command ----------------------------------------------------------------


def test_without_a_contact_line_the_sec_is_not_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("EDGAR_USER_AGENT", raising=False)
    record, corpus, universe = (tmp_path / n for n in ("r.sqlite", "c.sqlite", "u.txt"))
    for path in (record, corpus):
        Base.metadata.create_all(create_engine(f"sqlite:///{path}", future=True))
    universe.write_text("FLS", encoding="utf-8")
    given = ["--record", str(record), "--corpus", str(corpus), "--universe", str(universe)]
    args = build_parser().parse_args(["forward", "announcements", *given])
    assert args.func(args) == 2
    assert "the SEC is not asked" in capsys.readouterr().out


def test_the_night_survives_a_failed_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Last in the night, and never able to fail it: the prices are already kept."""
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "ops" / "forward_daily.py"
    spec = importlib.util.spec_from_file_location("forward_daily_under_test", path)
    assert spec is not None and spec.loader is not None
    daily = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daily)
    monkeypatch.setattr(daily, "OUT", tmp_path)

    def broken() -> argparse.ArgumentParser:
        raise RuntimeError("no network")

    monkeypatch.setattr("tradeit.cli.build_parser", broken)
    daily.check_announcements()
    assert "the capture stands: no network" in capsys.readouterr().err
