"""Company announcements as the screens receive them: worded, dated, qualified."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tradeit.api import create_app
from tradeit.api.announcements_route import (
    ITEM_WORDS,
    book_announcements,
    says,
    stock_announcements,
)
from tradeit.storage.tables import AnnouncementCheck, Base, CompanyAnnouncement

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.UTC)
ASKED = dt.datetime(2026, 12, 16, 3, 15, tzinfo=dt.UTC)
FLS, CLX = 1136, 1062


def announced(
    instrument_id: int = FLS,
    items: str | None = "5.02",
    at: dt.datetime = dt.datetime(2026, 12, 11, 21, 0, tzinfo=dt.UTC),
    **other: object,
) -> CompanyAnnouncement:
    values: dict[str, object] = {
        "instrument_id": instrument_id,
        "sec_cik": 30625,
        "accession": f"0001628280-26-{int(at.timestamp()) % 1_000_000:06d}",
        "form_type": "8-K",
        "items": items,
        "filed_on": at.date(),
        "accepted_at": at,
        "public_at": at,
        "public_at_source": "reported",
        "document": "fls.htm",
        "first_seen_at": ASKED,
        "source": "test",
    }
    return CompanyAnnouncement(**{**values, **other})


def checked(
    instrument_id: int = FLS, status: str = "ok", asked_at: dt.datetime = ASKED
) -> AnnouncementCheck:
    return AnnouncementCheck(
        symbol=f"S{instrument_id}",
        instrument_id=instrument_id,
        asked_at=asked_at,
        status=status,
        covers_from=asked_at.date() - dt.timedelta(days=365),
    )


@pytest.fixture
def forward() -> Iterator[Session]:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


# --- the words ---------------------------------------------------------------


def test_the_weightiest_kind_leads_and_the_attachment_list_is_left_out() -> None:
    assert says("7.01,2.02,9.01") == ["Financial results", "Information shared with investors"]
    assert says("5.02,1.03")[0] == "Bankruptcy or receivership"


def test_an_attachment_list_alone_is_still_said() -> None:
    assert says("9.01") == ["Documents only"]


def test_an_unknown_item_is_named_not_dropped() -> None:
    assert says("2.02,9.99")[0] == "An item TradeIt has no words for (9.99)"


def test_a_foreign_report_does_not_pretend_to_a_kind() -> None:
    assert "does not sort these" in says(None)[0]


def test_a_leadership_item_never_claims_somebody_left() -> None:
    """5.02 is also a pay award and a new director. The number does not say which."""
    words = ITEM_WORDS["5.02"].lower()
    assert "or in their pay" in words
    assert not {"left", "leaves", "resign", "fired"} & set(words.split())


# --- one book ------------------------------------------------------------------


def test_a_book_hears_only_about_its_own_stocks_and_only_lately(forward: Session) -> None:
    forward.add_all(
        [
            checked(FLS),
            announced(FLS),
            announced(FLS, at=NOW - dt.timedelta(days=8)),
            announced(CLX, at=NOW - dt.timedelta(days=1)),
        ]
    )
    told = book_announcements(forward, {FLS: "FLS"}, now=NOW)
    assert [i["reference"] for i in told["items"]] == ["FLS"]
    assert told["unchecked"] == []


def test_a_stock_the_sec_did_not_answer_for_is_not_called_quiet(forward: Session) -> None:
    forward.add_all([checked(FLS), checked(CLX, status="failed")])
    told = book_announcements(forward, {FLS: "FLS", CLX: "CLX"}, now=NOW)
    assert told["items"] == []
    assert (told["answered"], told["unchecked"]) == (1, ["CLX"])


def test_an_answer_goes_stale(forward: Session) -> None:
    """A job that stopped on Friday must not report a quiet week on Monday."""
    forward.add(checked(FLS, asked_at=NOW - dt.timedelta(days=3)))
    assert book_announcements(forward, {FLS: "FLS"}, now=NOW)["unchecked"] == ["FLS"]


def test_last_nights_failure_outranks_an_earlier_answer(forward: Session) -> None:
    forward.add_all(
        [checked(FLS, asked_at=ASKED - dt.timedelta(hours=24)), checked(FLS, status="failed")]
    )
    assert book_announcements(forward, {FLS: "FLS"}, now=NOW)["unchecked"] == ["FLS"]


# --- one stock -----------------------------------------------------------------


def test_the_link_goes_to_the_companys_own_document(forward: Session) -> None:
    forward.add_all([checked(), announced(accession="0001628280-26-077705")])
    (item,) = stock_announcements(forward, FLS, now=NOW)["items"]
    assert item["url"] == (
        "https://www.sec.gov/Archives/edgar/data/30625/000162828026077705/fls.htm"
    )


def test_an_evening_filing_is_marked_as_a_day_not_a_time(forward: Session) -> None:
    forward.add_all([checked(), announced(public_at_source="estimated")])
    (item,) = stock_announcements(forward, FLS, now=NOW)["items"]
    assert item["time_estimated"] is True


def test_a_stock_nobody_watches_is_not_a_quiet_one(forward: Session) -> None:
    forward.add_all([checked(FLS), checked(CLX)])
    told = stock_announcements(forward, 7, now=NOW)
    assert told["watched"] is False
    assert told["watched_stocks"] == 2


# --- the service ---------------------------------------------------------------


def test_a_record_from_before_the_table_existed_says_so(tmp_path: Path) -> None:
    """The dashboard opens files it did not write, so it must not need the table."""
    old, record = tmp_path / "forward.sqlite", tmp_path / "record.sqlite"
    for path in (old, record):
        engine = create_engine(f"sqlite:///{path}", future=True)
        Base.metadata.create_all(engine)
    for table in ("company_announcements", "announcement_checks"):
        Base.metadata.tables[table].drop(create_engine(f"sqlite:///{old}", future=True))
    app = create_app(f"sqlite:///{record}", None, f"sqlite:///{old}")
    told = TestClient(app).get(f"/announcements/{FLS}").json()
    assert told == {"available": False, "note": "The nightly run has not asked the SEC yet."}


def test_without_the_nightly_record_it_says_so(tmp_path: Path) -> None:
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    told = TestClient(create_app(f"sqlite:///{record}")).get(f"/announcements/{FLS}").json()
    assert told["available"] is False
