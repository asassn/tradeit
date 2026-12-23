"""What an annual report's cover says trades, and what that does to a share count.

The invariants, each one found on a real cover page:

- a depositary class under the stock's symbol sets the ratio, **whatever else**
  the cover lists under the same symbol -- Akari registers its ordinary
  shares under AKTX too;
- "Depository", misspelt, is still depositary; words glued by markup do not
  hide it;
- a ratio is read only per **one** receipt: "per share" in a par value is not
  that, and "ten ADSs representing one share" is refused, not read as one;
- a cover filed after the day, or one that does not list the stock's symbol,
  establishes nothing;
- sec.gov's refusal page, served with HTTP 200, stops a fetch rather than
  being stored as a cover.
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tradeit.research01.covers import (
    TABLE,
    Annual,
    SecRefused,
    build_covers,
    fetch_covers,
    is_depositary,
    parse_cover,
    shares_per_receipt,
)
from tradeit.research01.domicile import CoverRow, Report, basis_for
from tradeit.research01.fundamental_signals import Fact, FundamentalHistory
from tradeit.storage.tables import Base
from tradeit.valuation.multiples import shares_outstanding

ON = dt.date(2026, 9, 4)


def _row(label: str, *values: str) -> str:
    return "<tr><td>" + label + "</td>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


#: Akari's layout: a footnote column, and ordinary shares under the same symbol.
AKARI = (
    "<table>"
    + _row("Cover - USD ($)", "12 Months Ended")
    + _row("Document Type", "", "10-K")
    + _row("Entity Incorporation, State or Country Code", "", "X0")
    + _row(
        "Title of 12(b) Security",
        "",
        "American<br>Depository Shares, each representing 2,000 Ordinary Shares, "
        "par value $0.000000005 per share",
    )
    + _row("Trading Symbol", "", "AKTX")
    + _row("Title of 12(b) Security", "[1]", "Ordinary Shares, $0.000000005 par value per share*")
    + _row("Trading Symbol", "[1]", "AKTX")
    + "</table>"
)

#: Classes side by side in columns, one under each member heading.
COLUMNS = (
    "<table>"
    + _row("Document Type", "20-F", "", "")
    + _row(
        "Title of 12(b) Security",
        "",
        "Ordinary shares, NIS 0.01 par value",
        "Warrants to purchase ordinary shares",
    )
    + _row("Trading Symbol", "", "CHKP", "CHKPW")
    + "</table>"
)


def test_a_cover_is_read_class_by_class_with_its_symbol() -> None:
    cover = parse_cover(AKARI)
    assert cover.document_type == "10-K"
    assert cover.incorporation == "X0"
    assert [(c.symbol, c.title[:24]) for c in cover.classes] == [
        ("AKTX", "American Depository Shar"),
        ("AKTX", "Ordinary Shares, $0.0000"),
    ]


def test_classes_in_columns_are_paired_by_column() -> None:
    cover = parse_cover(COLUMNS)
    assert [(c.symbol, c.title[:8]) for c in cover.classes] == [
        ("CHKP", "Ordinary"),
        ("CHKPW", "Warrants"),
    ]


def test_a_class_flagged_as_having_no_symbol_has_none() -> None:
    page = (
        _row("Document Type", "20-F")
        + _row("Title of 12(b) Security", "American Depositary Shares")
        + _row("Trading Symbol", "PDD")
        + _row("Title of 12(b) Security", "Class A ordinary shares")
        + _row("No Trading Symbol Flag", "true")
    )
    assert [c.symbol for c in parse_cover(page).classes] == ["PDD", None]


def test_a_symbol_given_before_the_only_class_is_paired_with_it() -> None:
    page = (
        _row("Document Type", "20-F")
        + _row("Trading Symbol", "CHKP")
        + _row("Title of 12(b) Security", "Ordinary shares")
    )
    assert [(c.symbol, c.title) for c in parse_cover(page).classes] == [("CHKP", "Ordinary shares")]
    # With two classes, a lone symbol could be either's: left unpaired.
    two = page + _row("Title of 12(b) Security", "Warrants")
    assert all(c.symbol is None for c in parse_cover(two).classes)


def test_depositary_in_either_spelling_and_through_markup() -> None:
    assert is_depositary("American Depository Shares")
    assert is_depositary("one Americandepositary share")
    assert is_depositary("American Deposi tary Receipts")
    assert not is_depositary("Class A Common Stock, par value $0.001 per share")


@pytest.mark.parametrize(
    ("title", "ratio"),
    [
        ("American Depository Shares, each representing 2,000 Ordinary Shares", 2000.0),
        (
            "American Depositary Shares (one Americandepositary share representing four "
            "Class Aordinary shares, par value US$0.000005 per share)",
            4.0,
        ),
        ("American depositary shares, each representing two (2) ordinary shares", 2.0),
        ("ADSs, each representing one-fourth of one ordinary share", 0.25),
        ("ADSs, each representing 1/4 of one Ordinary Share", 0.25),
        ("ADSs, each representing the right to receive three ordinary shares", 3.0),
        ("ADSs, each representing two thousand ordinary shares", 2000.0),
        ("American Depositary Shares each representedby one Equity Share, par value 5", 1.0),
        ("American Depositary Shares, or ADSs, each representing one of our common shares", 1.0),
        ("American Depositary Share representing 100 Series B Shares, par value 50", 100.0),
    ],
)
def test_the_ratio_is_read_per_one_receipt(title: str, ratio: float) -> None:
    assert shares_per_receipt(title) == pytest.approx(ratio)


@pytest.mark.parametrize(
    "title",
    [
        # Ten receipts per share: read naively, one share per receipt, ten
        # times too many.
        "Ten American Depositary Shares representing one ordinary share",
        # "per share" belongs to the par value, and is not "each".
        "American Depositary Shares representing four ordinary shares, par value 1 per share",
        "American Depositary Shares",
        "ADSs, each representing several ordinary shares",
    ],
)
def test_a_ratio_not_stated_plainly_is_refused(title: str) -> None:
    assert shares_per_receipt(title) is None


# -- what the cover does to the share count -------------------------------------------

FOREIGN = [Report("10-K", dt.date(2026, 3, 30), "GB", "")]
DOMESTIC = [Report("10-K", dt.date(2026, 2, 17), "US", "DE")]


def _cover(
    *classes: tuple[str, str | None], filed: dt.date = dt.date(2026, 3, 30)
) -> list[CoverRow]:
    return [CoverRow("10-K", filed, title, symbol) for title, symbol in classes]


AKARI_CLASSES = _cover(
    ("American Depository Shares, each representing 2,000 Ordinary Shares", "AKTX"),
    ("Ordinary Shares, par value per share", "AKTX"),
)


def test_a_domestic_company_needs_no_cover() -> None:
    got = basis_for(DOMESTIC, [], "PLTR", ON)
    assert (got.ratio, got.doubt, got.note) == (1.0, None, None)


def test_a_depositary_class_under_the_symbol_sets_the_ratio() -> None:
    got = basis_for(FOREIGN, AKARI_CLASSES, "AKTX", ON)
    assert got.ratio == 2000.0 and got.doubt is None
    assert got.note is not None and "2000" in got.note and "30 March 2026" in got.note


def test_own_shares_under_the_symbol_are_counted_as_they_are() -> None:
    got = basis_for(FOREIGN, _cover(("Ordinary shares, $0.10 par value", "MDT")), "MDT", ON)
    assert got.ratio == 1.0 and got.doubt is None
    assert got.note is not None and "directly" in got.note


def test_symbols_compare_without_punctuation() -> None:
    got = basis_for(FOREIGN, _cover(("Class B ordinary shares", "BRK-B, BRK-A")), "BRK.B", ON)
    assert got.ratio == 1.0


@pytest.mark.parametrize(
    ("cover", "ticker", "said"),
    [
        (_cover(("Ordinary shares", "ELSE")), "AKTX", "lists no class trading as AKTX"),
        (_cover(("American Depositary Shares", "PDD")), "PDD", "does not say plainly"),
        (_cover(("Warrants, each for one ordinary share", "AKTXW")), "AKTXW", "not the company"),
        # Filed after the day: not yet readable.
        (
            _cover(("Ordinary shares", "MDT"), filed=dt.date(2026, 9, 4)),
            "MDT",
            "incorporated in the United Kingdom",
        ),
    ],
)
def test_a_cover_that_does_not_settle_it_keeps_the_figures_withheld(
    cover: list[CoverRow], ticker: str, said: str
) -> None:
    got = basis_for(FOREIGN, cover, ticker, ON)
    assert got.ratio is None
    assert got.doubt is not None and said in got.doubt


@pytest.mark.parametrize(
    "title",
    [
        "Class A ordinary shares included as part of the units",
        "Common Shares, $0.001 par value, including associated Preferred Share Purchase Rights",
    ],
)
def test_a_title_is_judged_by_how_it_begins(title: str) -> None:
    assert basis_for(FOREIGN, _cover((title, "SPAC")), "SPAC", ON).ratio == 1.0


def test_units_and_warrants_are_not_the_company_s_shares() -> None:
    for title in (
        "Units, each consisting of one Class A ordinary share and one-half of one warrant",
        "Redeemable warrants, each exercisable for one Class A ordinary share",
    ):
        assert basis_for(FOREIGN, _cover((title, "SPACU")), "SPACU", ON).ratio is None


def test_without_a_ticker_nothing_can_be_matched() -> None:
    assert basis_for(FOREIGN, AKARI_CLASSES, None, ON).ratio is None


def test_the_ratio_divides_the_filed_count() -> None:
    later = ON + dt.timedelta(days=1)
    shares = Fact("CommonStockSharesOutstanding", dt.date(2026, 6, 30), 0, 8_000.0, ON)
    history = FundamentalHistory([shares])
    history.share_ratio = 4.0
    got = shares_outstanding(history, later)
    assert got is not None and got.value == pytest.approx(2_000.0)


# -- fetching and building ------------------------------------------------------------

ANNUAL = Annual(1541157, "0001493152-26-013664", "10-K", dt.date(2026, 3, 30))


def test_a_fetch_keeps_the_page_and_where_it_came_from(tmp_path: Path) -> None:
    asked: list[str] = []

    def opener(request: urllib.request.Request) -> bytes:
        asked.append(request.full_url)
        assert request.get_header("User-agent") == "test agent"
        return AKARI.encode()

    report = fetch_covers([ANNUAL], tmp_path, user_agent="test agent", rate=1000, opener=opener)
    assert report.fetched == 1
    assert asked == ["https://www.sec.gov/Archives/edgar/data/1541157/000149315226013664/R1.htm"]
    meta = json.loads((tmp_path / "1541157" / f"{ANNUAL.accession}.json").read_text())
    assert (meta["form"], meta["filed"], meta["http_status"]) == ("10-K", "2026-03-30", 200)
    # Resumable: a cover on disk is not asked for again.
    again = fetch_covers([ANNUAL], tmp_path, user_agent="test agent", rate=1000, opener=opener)
    assert (again.already_on_disk, len(asked)) == (1, 1)


def test_the_refusal_page_stops_the_fetch_and_is_not_kept(tmp_path: Path) -> None:
    def opener(_: urllib.request.Request) -> bytes:
        return b"<html>Your Request Originates from an Undeclared Automated Tool</html>"

    with pytest.raises(SecRefused):
        fetch_covers([ANNUAL], tmp_path, user_agent="test agent", rate=1000, opener=opener)
    assert not list(tmp_path.rglob("*.htm"))


def test_a_missing_page_is_recorded_not_fatal(tmp_path: Path) -> None:
    def opener(request: urllib.request.Request) -> bytes:
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)  # type: ignore[arg-type]

    report = fetch_covers([ANNUAL], tmp_path, user_agent="test agent", rate=1000, opener=opener)
    assert report.failed == ["1541157 HTTP 404"]


def test_fetching_needs_an_identity(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        fetch_covers([ANNUAL], tmp_path, user_agent=" ")


def test_the_table_is_built_from_the_pages_on_disk(tmp_path: Path) -> None:
    covers = tmp_path / "covers"
    fetch_covers([ANNUAL], covers, user_agent="t", rate=1000, opener=lambda _: AKARI.encode())
    wrong = Annual(1541157, "0001493152-25-000001", "20-F", dt.date(2025, 3, 30))
    fetch_covers([wrong], covers, user_agent="t", rate=1000, opener=lambda _: AKARI.encode())
    engine = create_engine(f"sqlite:///{tmp_path / 'c.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.execute(
            text("insert into issuers (issuer_id, display_name, source) values (7, 'X', 't')")
        )
        s.execute(
            text(
                "insert into issuer_identifiers (issuer_id, namespace, value, value_normalized, "
                "role, citation, source) values (7, 'sec_cik', '1541157', '1541157', 'primary', "
                "'t', 't')"
            )
        )
        s.commit()
        report = build_covers(s, covers)
        rows = s.execute(
            text(f"select form, symbol, status from {TABLE} order by filed, title")
        ).all()
    assert (report.covers, report.read, report.unreadable, report.classes) == (2, 1, 1, 2)
    # The page served for the 20-F says 10-K: it is not that report's cover.
    assert rows[0][0] == "20-F" and rows[0][2].startswith("not the cover of the 20-F")
    assert [r[1:] for r in rows[1:]] == [("AKTX", "read"), ("AKTX", "read")]


def test_a_split_after_the_count_withholds_it_with_the_reason() -> None:
    from tradeit.valuation.multiples import no_shares_reason

    later = ON + dt.timedelta(days=1)
    count = Fact("CommonStockSharesOutstanding", dt.date(2025, 3, 31), 0, 7_652.0, ON)
    history = FundamentalHistory([count])
    # HDFC Bank's shape: a two-for-one bonus after the count it last filed.
    history.splits = ((dt.date(2025, 9, 8), 2.0),)
    assert shares_outstanding(history, later) is None
    assert "split 2 for 1 on 2025-09-08" in no_shares_reason(history, later)
    # A split before the date the count describes is already inside it.
    history.splits = ((dt.date(2025, 1, 2), 2.0),)
    assert shares_outstanding(history, later) is not None
