"""Whether a filed share count counts the shares that trade here.

The invariants, each one a way a simpler rule was wrong on the real corpus:

- a company whose stock trades as depositary receipts files a count of its
  **own** shares, so its figures per share are withheld rather than computed
  -- Akari Therapeutics' market value came out 2,000 times too large;
- a 10-K is **not** proof of a domestic company: Akari and Zai Lab file 10-Ks;
- a country code is never read as a state: ``KY`` is the Cayman Islands and
  Kentucky, and reading it as Kentucky made Zai Lab American;
- a report that leaves incorporation blank is **not** domestic, and an
  earlier report that states it is used instead;
- with no record at all, or no table, the answer is withheld, never assumed.
"""

from __future__ import annotations

import datetime as dt
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.research01 import industry
from tradeit.research01.domicile import (
    _US,
    TABLE,
    Report,
    build_domicile,
    doubt_for,
    doubts_on,
    share_count_doubt,
)
from tradeit.research01.fundamental_signals import Fact, FundamentalHistory
from tradeit.research01.industry import build_industry, industry_comparison
from tradeit.research01.readmodel import _CREATE as SUMMARY_CREATE
from tradeit.storage.tables import Base
from tradeit.valuation.cashflow import enterprise_value
from tradeit.valuation.multiples import (
    PriceBar,
    Unresolved,
    price_to_book,
    price_to_earnings,
    shares_outstanding,
)

ON = dt.date(2026, 9, 4)


def _r(form: str, filed: str, countryinc: str = "", stprinc: str = "") -> Report:
    return Report(form, dt.date.fromisoformat(filed), countryinc, stprinc)


# -- the rule -----------------------------------------------------------------


def test_a_domestic_company_incorporated_in_a_state_is_used() -> None:
    assert doubt_for([_r("10-K", "2026-02-20", "US", "DE")], ON) is None
    # Incorporation in a state with the country left blank is still domestic.
    assert doubt_for([_r("10-Q", "2026-05-01", "", "NV")], ON) is None


def test_a_10k_from_a_company_incorporated_abroad_is_withheld() -> None:
    # Akari's shape: a 10-K filer, incorporated in England, trading as ADSs.
    got = doubt_for([_r("10-Q", "2026-05-19", "GB")], ON)
    assert got is not None
    assert "the United Kingdom" in got
    assert "depositary receipts" in got


def test_a_country_code_is_never_read_as_a_state() -> None:
    # KY is the Cayman Islands as a country and Kentucky as a state; CA is
    # Canada and California; DE Germany and Delaware.
    for code, country in (("KY", "the Cayman Islands"), ("CA", "Canada"), ("DE", "Germany")):
        got = doubt_for([_r("10-K", "2026-02-26", code)], ON)
        assert got is not None and country in got, code


def test_a_foreign_annual_report_is_withheld_whatever_it_says_of_incorporation() -> None:
    for form in ("20-F", "40-F", "20-F/A"):
        got = doubt_for([_r(form, "2026-04-20", "US")], ON)
        assert got is not None and f"Form {form.split('/')[0]}" in got


def test_a_blank_report_reads_the_last_one_that_states_incorporation() -> None:
    # Logitech's shape: the latest reports leave it blank, older ones say so.
    reports = [_r("10-K", "2019-05-20", "CH"), _r("10-K", "2026-05-21"), _r("10-Q", "2026-01-28")]
    got = doubt_for(reports, ON)
    assert got is not None and "Switzerland" in got and "20 May 2019" in got
    assert doubt_for([_r("10-K", "2019-02-01", "US", "DE"), _r("10-K", "2026-02-01")], ON) is None


def test_no_statement_of_incorporation_is_withheld_not_assumed_domestic() -> None:
    got = doubt_for([_r("10-K", "2026-02-11"), _r("10-Q", "2026-04-30")], ON)
    assert got is not None and "None of its reports" in got
    assert doubt_for([], ON) is not None


def test_the_blank_code_is_not_a_state() -> None:
    # The list once held an empty string, which made "says nothing" domestic.
    assert "" not in _US
    assert len(_US) == 56


def test_incorporation_is_read_as_of_the_day() -> None:
    # Medtronic's shape: a US company until it moved to Ireland in 2015.
    reports = [_r("10-Q", "2014-11-26", "US", "MN"), _r("10-Q", "2015-06-01", "IE")]
    assert doubt_for(reports, dt.date(2015, 1, 2)) is None
    assert doubt_for(reports, dt.date(2016, 1, 4)) is not None
    # Strictly before: a report filed that day was not yet readable.
    assert doubt_for(reports, dt.date(2015, 6, 1)) is None


# -- what the rule withholds ---------------------------------------------------


def _shares_history(doubt: str | None) -> FundamentalHistory:
    facts = [
        Fact("CommonStockSharesOutstanding", dt.date(2026, 6, 30), 0, 91_600_000_000.0, ON),
        Fact("StockholdersEquity", dt.date(2026, 6, 30), 0, 20_000_000.0, ON),
    ]
    quarters = (
        dt.date(2025, 9, 30),
        dt.date(2025, 12, 31),
        dt.date(2026, 3, 31),
        dt.date(2026, 6, 30),
    )
    facts += [Fact("NetIncomeLoss", end, 1, 1e6, ON) for end in quarters]
    return FundamentalHistory(facts, share_count_doubt=doubt)


def test_a_doubt_withholds_every_figure_divided_by_a_share_count() -> None:
    later = ON + dt.timedelta(days=1)
    price = PriceBar(session_date=later, close=11.47)
    plain = _shares_history(None)
    assert shares_outstanding(plain, later) is not None
    reason = "It is incorporated in the United Kingdom."
    doubted = _shares_history(reason)
    assert shares_outstanding(doubted, later) is None
    for result in (
        price_to_earnings(price, doubted, later),
        price_to_book(price, doubted, later),
        enterprise_value(price, doubted, later),
    ):
        assert isinstance(result, Unresolved)
        assert result.reason == reason


# -- building and reading the table ---------------------------------------------

_SUB_HEADER = "adsh\tcik\tname\tcountryinc\tstprinc\tform\tfiled\n"


def _archive(root: Path, quarter: str, *rows: tuple[str, int, str, str, str, str]) -> None:
    body = "".join(
        f"{adsh}\t{cik}\tX\t{ci}\t{si}\t{form}\t{filed}\n"
        for adsh, cik, ci, si, form, filed in rows
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("sub.txt", _SUB_HEADER + body)
        z.writestr("num.txt", "adsh\ttag\n")
    (root / f"{quarter}.zip").write_bytes(buffer.getvalue())


@pytest.fixture
def corpus(tmp_path: Path) -> sessionmaker[Session]:
    engine = create_engine(f"sqlite:///{tmp_path / 'corpus.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(SUMMARY_CREATE))
        for iid, cik in ((1, 320193), (2, 1541157)):
            c.execute(
                text("insert into issuers (issuer_id, display_name, source) values (:i, 'X', 't')"),
                {"i": iid},
            )
            c.execute(
                text(
                    "insert into issuer_identifiers (issuer_id, namespace, value, "
                    "value_normalized, role, citation, source) values "
                    "(:i, 'sec_cik', :c, :c, 'primary', 'test', 'test')"
                ),
                {"i": iid, "c": str(cik)},
            )
            c.execute(
                text(
                    "insert into securities (security_id, issuer_id, security_type, currency, "
                    "source) values (:i, :i, 'common_stock', 'USD', 't')"
                ),
                {"i": iid},
            )
            c.execute(
                text(
                    "insert into security_summary (security_id, ticker, issuer_name, "
                    "last_session, built_at) values (:i, :t, 'X', '2026-09-04', '2026-11-17')"
                ),
                {"i": iid, "t": f"T{iid}"},
            )
    return sessionmaker(bind=engine, future=True)


def _fsds(tmp_path: Path) -> Path:
    root = tmp_path / "fsds"
    root.mkdir()
    _archive(
        root,
        "2026q2",
        ("a1", 320193, "US", "CA", "10-Q", "20260501"),
        ("a2", 1541157, "GB", "", "10-Q", "20260519"),
        ("a3", 1541157, "GB", "", "S-1", "20260520"),  # not a periodic report
        ("a4", 999999, "US", "DE", "10-K", "20260201"),  # not in the corpus
    )
    _archive(root, "2026q1")  # a quarter with nothing for these issuers
    return root


def test_the_build_keeps_periodic_reports_verbatim(
    corpus: sessionmaker[Session], tmp_path: Path
) -> None:
    with corpus() as s:
        report = build_domicile(s, _fsds(tmp_path))
        rows = s.execute(
            text(f"select issuer_id, form, filed, countryinc, stprinc from {TABLE} order by 1")
        ).all()
    assert [tuple(r) for r in rows] == [
        (1, "10-Q", "2026-05-01", "US", "CA"),
        (2, "10-Q", "2026-05-19", "GB", ""),
    ]
    assert (report.reports, report.issuers, report.doubted_now) == (2, 2, 1)
    assert report.empty_archives == ["2026q1"]


def test_an_unreadable_archive_refuses(corpus: sessionmaker[Session], tmp_path: Path) -> None:
    root = _fsds(tmp_path)
    (root / "2026q3.zip").write_bytes(b"not a zip")
    with corpus() as s, pytest.raises(zipfile.BadZipFile):
        build_domicile(s, root)


def test_reading_fails_closed_without_the_table(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        got = doubts_on(s, [1, 2], ON)
    assert all(reason is not None and "build-domicile" in reason for reason in got.values())


def test_one_security_is_judged_by_its_issuer(
    corpus: sessionmaker[Session], tmp_path: Path
) -> None:
    with corpus() as s:
        build_domicile(s, _fsds(tmp_path))
        assert share_count_doubt(s, 1, ON) is None
        assert "the United Kingdom" in (share_count_doubt(s, 2, ON) or "")
        assert share_count_doubt(s, 404, ON) is not None


def _loader(_: Session, sid: int, as_of: dt.date) -> Any:
    filed = as_of - dt.timedelta(days=30)  # readable only strictly after it was filed
    shares = Fact("CommonStockSharesOutstanding", dt.date(2026, 6, 30), 0, 1_000_000.0, filed)
    bars = [(as_of - dt.timedelta(days=365), 10.0), (as_of, 10.0)]
    return bars, 10.0, FundamentalHistory([shares])


def test_the_industry_table_withholds_and_says_why(
    corpus: sessionmaker[Session], tmp_path: Path
) -> None:
    with corpus() as s:
        for iid in (1, 2):
            s.execute(
                text(
                    "insert into issuer_sic_observations (issuer_id, sic_code, sic_description, "
                    "division, observed_on, accession, knowledge_time, source) values "
                    "(:i, 2834, '', 'x', '2025-03-01', :a, '2026-01-01', 'test')"
                ),
                {"i": iid, "a": f"acc-{iid}"},
            )
        s.commit()
        build_domicile(s, _fsds(tmp_path))
        report = build_industry(s, loader=_loader)
        assert report.shares_withheld == 1
        caps = dict(s.execute(text(f"select security_id, market_cap from {industry.TABLE}")).all())
        assert caps == {1: pytest.approx(10_000_000.0), 2: None}
        foreign = industry_comparison(s, 2)
        domestic = industry_comparison(s, 1)
    assert "the United Kingdom" in foreign["share_count_doubt"]
    assert domestic["share_count_doubt"] is None
    assert any("depositary receipts" in c for c in domestic["caveats"])


def test_only_dollar_figures_reach_the_calculations(corpus: sessionmaker[Session]) -> None:
    """PDD's equity is first filed in dollars for some years and yuan for
    others. Read together, the latest figure is seven times too large."""
    from tradeit.api.valuation_route import _history_for

    with corpus() as s:
        # PDD's real shape: 2024 first filed in dollars, 2025 in yuan.
        for unit, value, year, filed in (
            ("USD", 100.0, 2024, "2025-04-28"),
            ("CNY", 700.0, 2025, "2026-04-29"),
        ):
            s.execute(
                text(
                    "insert into security_fundamental_facts (security_id, metric, fiscal_year, "
                    "fiscal_period, duration_qtrs, period_end, event_time, knowledge_time, "
                    "knowledge_source, value, unit, basis, source) values (2, "
                    "'StockholdersEquity', :y, 'I', 0, :end, :filed, :filed, 'fsds', :v, :u, "
                    "'as_reported', 'test')"
                ),
                {"v": value, "u": unit, "y": year, "end": f"{year}-12-31", "filed": filed},
            )
        s.commit()
        history = _history_for(s, 2)
    got = history.instant_known_by("StockholdersEquity", ON)
    assert got is not None and got.value == pytest.approx(100.0)
