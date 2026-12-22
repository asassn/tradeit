"""Each stock beside its industry: the rules that keep the comparison honest.

Every test is synthetic. The invariants are the ones that would produce a
confident wrong answer if lost: a company compared with its own other share
class, a group widened to a division, a blank read as zero, a date taken from
two stray bars, a revenue line that "starts" in 2018.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tradeit.edgar.sic_titles import SIC_TITLES, title_of
from tradeit.research01 import industry
from tradeit.research01.fundamental_signals import Fact, FundamentalHistory
from tradeit.research01.industry import (
    MIN_PEERS,
    TABLE,
    build_industry,
    figures_for,
    holdings_by_industry,
    industry_comparison,
    revenue_growth,
)
from tradeit.research01.readmodel import _CREATE as SUMMARY_CREATE
from tradeit.storage.tables import Base

ON = dt.date(2026, 9, 4)


# -- the SEC's names ----------------------------------------------------------


def test_titles_are_the_secs_words_verbatim() -> None:
    assert title_of(2834) == "PHARMACEUTICAL PREPARATIONS"
    assert title_of(7372) == "SERVICES-PREPACKAGED SOFTWARE"
    assert len(SIC_TITLES) == 444


def test_a_code_off_the_list_has_no_borrowed_name() -> None:
    # 1044 is in the corpus and not on the SEC's list; it stays a number.
    assert title_of(1044) is None
    assert title_of(None) is None


# -- revenue growth -----------------------------------------------------------


def _fy(metric: str, year: int, value: float, known: dt.date | None = None) -> Fact:
    end = dt.date(year, 12, 31)
    return Fact(metric, end, 4, value, known or dt.date(year + 1, 2, 20))


def test_revenue_growth_reads_across_the_2018_renaming() -> None:
    # The line moved tags between the two years. Read either alone and there
    # is no growth figure; coalesced, it is the business's growth.
    history = FundamentalHistory(
        [
            _fy("Revenues", 2017, 100.0),
            _fy("RevenueFromContractWithCustomerExcludingAssessedTax", 2018, 110.0),
        ]
    )
    assert revenue_growth(history, dt.date(2019, 6, 1)) == pytest.approx(0.10)


def test_revenue_growth_refuses_a_stale_year() -> None:
    history = FundamentalHistory([_fy("Revenues", 2020, 100.0), _fy("Revenues", 2021, 120.0)])
    assert revenue_growth(history, dt.date(2022, 6, 1)) == pytest.approx(0.20)
    # Fifteen months after the filing, a company that stopped filing has none.
    assert revenue_growth(history, dt.date(2023, 9, 1)) is None


def test_revenue_growth_needs_the_year_before_not_any_earlier_year() -> None:
    history = FundamentalHistory([_fy("Revenues", 2019, 100.0), _fy("Revenues", 2021, 150.0)])
    assert revenue_growth(history, dt.date(2022, 6, 1)) is None


def test_revenue_growth_refuses_a_non_positive_base() -> None:
    history = FundamentalHistory([_fy("Revenues", 2020, 0.0), _fy("Revenues", 2021, 50.0)])
    assert revenue_growth(history, dt.date(2022, 6, 1)) is None


# -- one stock's figures ----------------------------------------------------


def _bars(points: dict[dt.date, float]) -> list[tuple[dt.date, float]]:
    return sorted(points.items())


def test_price_changes_come_from_the_nearest_earlier_session() -> None:
    bars = _bars(
        {
            ON - dt.timedelta(days=366): 50.0,  # within a week of a year ago
            ON - dt.timedelta(days=93): 80.0,  # within a week of 91 days ago
            ON: 100.0,
        }
    )
    got = figures_for(bars, None, FundamentalHistory([]), ON)
    assert got.change_12m == pytest.approx(1.0)
    assert got.change_3m == pytest.approx(0.25)


def test_no_print_near_the_date_is_no_change_not_a_change_from_elsewhere() -> None:
    bars = _bars({ON - dt.timedelta(days=400): 50.0, ON: 100.0})
    got = figures_for(bars, None, FundamentalHistory([]), ON)
    assert got.change_12m is None
    assert got.change_3m is None


def test_a_stock_that_did_not_print_on_the_day_has_no_changes() -> None:
    bars = _bars({ON - dt.timedelta(days=365): 50.0, ON - dt.timedelta(days=1): 100.0})
    got = figures_for(bars, None, FundamentalHistory([]), ON)
    assert got.change_12m is None


def test_without_a_print_there_is_no_multiple_and_no_size() -> None:
    got = figures_for(_bars({ON: 10.0}), None, FundamentalHistory([]), ON)
    assert (got.price_to_earnings, got.price_to_book, got.fcf_yield, got.market_cap) == (
        None,
        None,
        None,
        None,
    )


# -- the corpus ---------------------------------------------------------------


@pytest.fixture
def corpus(tmp_path: Any) -> sessionmaker[Session]:
    engine = create_engine(f"sqlite:///{tmp_path / 'corpus.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(SUMMARY_CREATE))
    return sessionmaker(bind=engine, future=True)


def _company(
    s: Session,
    issuer: int,
    *,
    securities: tuple[int, ...],
    sic: int | None,
    last_session: str = "2026-09-04",
    tickers: tuple[str, ...] = (),
) -> None:
    s.execute(
        text("insert into issuers (issuer_id, display_name, source) values (:i, :n, 'edgar')"),
        {"i": issuer, "n": f"COMPANY {issuer}"},
    )
    for n, sid in enumerate(securities):
        s.execute(
            text(
                "insert into securities (security_id, issuer_id, security_type, currency, "
                "source) values (:s, :i, 'common_stock', 'USD', 'edgar')"
            ),
            {"s": sid, "i": issuer},
        )
        s.execute(
            text(
                "insert into security_summary (security_id, ticker, issuer_name, last_session, "
                "built_at) values (:s, :t, :n, :d, '2026-11-17')"
            ),
            {
                "s": sid,
                "t": tickers[n] if n < len(tickers) else f"T{sid}",
                "n": f"COMPANY {issuer}",
                "d": last_session,
            },
        )
    if sic is not None:
        s.execute(
            text(
                "insert into issuer_sic_observations (issuer_id, sic_code, sic_description, "
                "division, observed_on, accession, knowledge_time, source) values "
                "(:i, :c, '', 'x', '2025-03-01', :a, '2026-01-01', 'test')"
            ),
            {"i": issuer, "c": sic, "a": f"acc-{issuer}"},
        )


def _fake_loader(values: dict[int, float]) -> industry.Loader:
    """Bars that give each security a 12-month change of ``values[sid]``."""

    def load(
        _: Session, sid: int, as_of: dt.date
    ) -> tuple[list[tuple[dt.date, float]], float | None, FundamentalHistory]:
        change = values.get(sid, 0.0)
        bars = [(as_of - dt.timedelta(days=365), 100.0), (as_of, 100.0 * (1 + change))]
        return bars, None, FundamentalHistory([])

    return load


def test_the_date_is_the_day_most_stocks_end_not_the_latest(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        for i in range(1, 7):
            _company(s, i, securities=(i,), sic=2834)
        # Two stray series run ten days later. Taking the latest date would
        # compare them with nobody.
        _company(s, 90, securities=(90,), sic=2834, last_session="2026-09-14")
        _company(s, 91, securities=(91,), sic=1040, last_session="2026-09-14")
        s.commit()
        report = build_industry(s, loader=_fake_loader({}))
        assert report.as_of == ON
        assert report.securities == 6
        ids = {r[0] for r in s.execute(text(f"select security_id from {TABLE}"))}
        assert ids == {1, 2, 3, 4, 5, 6}


def test_a_corpus_without_the_summary_is_refused(tmp_path: Any) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'bare.sqlite'}", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as s, pytest.raises(RuntimeError, match="build-summary"):
        build_industry(s, loader=_fake_loader({}))


def test_an_unprepared_corpus_says_so_rather_than_comparing_nothing(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["available"] is False
    assert "build-industry" in got["note"]


def _build(corpus: sessionmaker[Session], changes: dict[int, float]) -> None:
    with corpus() as s:
        build_industry(s, loader=_fake_loader(changes))


def test_peers_are_the_same_code_and_the_position_is_counted(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        for i in range(1, 8):  # the stock and six peers: no widening
            _company(s, i, securities=(i,), sic=2834)
        _company(s, 50, securities=(50,), sic=2835)  # next code: not a peer at 4 digits
        s.commit()
    _build(corpus, {1: 0.30, 2: 0.10, 3: 0.20, 4: 0.40, 5: 0.50, 6: -0.10, 7: 0.0, 50: 9.0})
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["available"] is True
    assert got["group"]["digits"] == 4
    assert got["group"]["label"] == "PHARMACEUTICAL PREPARATIONS"
    assert got["group"]["companies"] == 6
    year = next(m for m in got["measures"] if m["key"] == "change_12m")
    assert year["value"] == pytest.approx(0.30)
    assert year["median"] == pytest.approx(0.15)
    assert year["position"] == {"below": 4, "above": 2, "level": 0}
    assert all(p["security_id"] != 50 for p in got["peers"])


def test_a_thin_code_widens_one_digit_at_a_time_and_says_so(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)
        _company(s, 2, securities=(2,), sic=2834)
        for i in range(3, 3 + MIN_PEERS):
            _company(s, i, securities=(i,), sic=2836)  # same three digits
        _company(s, 40, securities=(40,), sic=2911)  # same division only
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["group"]["digits"] == 3
    assert got["group"]["widened"] is True
    assert got["group"]["companies"] == 1 + MIN_PEERS
    assert {c["code"] for c in got["group"]["codes"]} == {2834, 2836}


def test_it_never_widens_to_the_division(corpus: sessionmaker[Session]) -> None:
    # Only companies elsewhere in Manufacturing: two digits is as far as it
    # goes, and a short group is shown as thin rather than padded.
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)
        _company(s, 2, securities=(2,), sic=2899)
        for i in range(3, 12):
            _company(s, i, securities=(i,), sic=3711)
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["group"]["digits"] == 2
    assert got["group"]["companies"] == 1
    assert got["group"]["thin"] is True


def test_a_company_is_never_its_own_peer(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        # The stock has a second class; another issuer has two classes too.
        _company(s, 1, securities=(1, 2), sic=4813)
        _company(s, 3, securities=(30, 31), sic=4813)
        for i in range(4, 10):
            _company(s, i, securities=(i,), sic=4813)
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 1)
    peers = {p["security_id"] for p in got["peers"]}
    assert 2 not in peers  # its own other class
    assert len(peers & {30, 31}) == 1  # one class stands for the other issuer
    assert got["group"]["companies"] == 7


def test_a_blank_is_counted_out_not_read_as_zero(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        for i in range(1, 8):
            _company(s, i, securities=(i,), sic=6022)
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        s.execute(text(f"update {TABLE} set price_to_earnings = 10.0 where security_id = 2"))
        s.execute(text(f"update {TABLE} set price_to_earnings = 30.0 where security_id = 3"))
        s.commit()
        got = industry_comparison(s, 1)
    pe = next(m for m in got["measures"] if m["key"] == "price_to_earnings")
    assert pe["value"] is None
    assert pe["peers_with_value"] == 2
    assert pe["median"] == pytest.approx(20.0)
    assert pe["position"] is None


def test_no_code_on_record_is_said_plainly(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=None)
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["available"] is False
    assert "no industry code" in got["note"]


def test_a_stock_that_did_not_trade_on_the_day_is_not_compared(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)
        _company(s, 2, securities=(2,), sic=2834, last_session="2020-01-02")
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 2)
    assert got["available"] is False
    assert "2026-09-04" in got["note"]


def test_every_payload_carries_its_date(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        for i in range(1, 8):
            _company(s, i, securities=(i,), sic=2834)
        s.commit()
    _build(corpus, {})
    with corpus() as s:
        got = industry_comparison(s, 1)
    assert got["as_of"] == "2026-09-04"
    assert any("2026-09-04" in c for c in got["caveats"])


# -- a book's holdings by industry ---------------------------------------------


def test_holdings_group_by_the_division_the_risk_check_reads(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)  # Manufacturing
        _company(s, 2, securities=(2,), sic=3711)  # Manufacturing
        _company(s, 3, securities=(3,), sic=6022)  # Finance
        _company(s, 4, securities=(4,), sic=None)
        s.commit()
        got = holdings_by_industry(
            s,
            [
                {"instrument_id": 1, "reference": "AAA", "market_value": 3000.0},
                {"instrument_id": 2, "reference": "BBB", "market_value": 1000.0},
                {"instrument_id": 3, "reference": "CCC", "market_value": 2000.0},
                {"instrument_id": 4, "reference": "DDD", "market_value": 500.0},
            ],
            10_000.0,
            ON,
        )
    names = [d["division"] for d in got["divisions"]]
    assert names == ["Manufacturing", "Finance, Insurance and Real Estate", None]
    manufacturing = got["divisions"][0]
    assert manufacturing["share"] == pytest.approx(0.40)
    assert [h["industry"] for h in manufacturing["holdings"]] == [
        "PHARMACEUTICAL PREPARATIONS",
        "MOTOR VEHICLES & PASSENGER CAR BODIES",
    ]


def test_a_holding_without_a_price_has_no_share_and_neither_does_its_group(
    corpus: sessionmaker[Session],
) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)
        _company(s, 2, securities=(2,), sic=2836)
        s.commit()
        got = holdings_by_industry(
            s,
            [
                {"instrument_id": 1, "reference": "AAA", "market_value": 3000.0},
                {"instrument_id": 2, "reference": "BBB", "market_value": None},
            ],
            10_000.0,
            ON,
        )
    assert got["divisions"][0]["share"] is None
    assert got["divisions"][0]["holdings"][0]["share"] == pytest.approx(0.30)


def test_the_industry_is_the_one_in_force_that_day(corpus: sessionmaker[Session]) -> None:
    with corpus() as s:
        _company(s, 1, securities=(1,), sic=2834)
        s.execute(
            text(
                "insert into issuer_sic_observations (issuer_id, sic_code, sic_description, "
                "division, observed_on, accession, knowledge_time, source) values "
                "(1, 7372, '', 'x', '2026-11-01', 'acc-later', '2026-11-02', 'test')"
            )
        )
        s.commit()
        holding = [{"instrument_id": 1, "reference": "AAA", "market_value": 1.0}]
        before = holdings_by_industry(s, holding, 10.0, ON)
        after = holdings_by_industry(s, holding, 10.0, dt.date(2026, 12, 1))
    assert before["divisions"][0]["holdings"][0]["sic_code"] == 2834
    assert after["divisions"][0]["holdings"][0]["sic_code"] == 7372


def test_without_a_corpus_the_grouping_says_why() -> None:
    got = holdings_by_industry(None, [], 1.0, ON)
    assert got["available"] is False
