"""``/paper``: the home screen, read from the book the nightly run records.

The book here is written with the same writers the run uses. What is pinned is
what the route decides on its own: which input is missing, that an unrecorded
book is not an empty one, that a holding with no captured price is not shown at
cost, and that an ambiguous ticker is not guessed.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api import create_app
from tradeit.api.paper_route import NOT_RECORDED
from tradeit.core.enums import PositionStatus, Side, TradingMode
from tradeit.observability.portfolio_record import (
    record_portfolio,
    record_portfolio_snapshot,
    record_position,
)
from tradeit.portfolio.base import PortfolioState, PositionState
from tradeit.storage.tables import Base, OhlcvBar, Order, SymbolAlias

DAY = dt.date(2026, 11, 27)


def _db(path: Path) -> tuple[str, Session]:
    dsn = f"sqlite:///{path}"
    engine = create_engine(dsn, future=True)
    Base.metadata.create_all(engine)
    return dsn, sessionmaker(bind=engine, future=True)()


@pytest.fixture
def record(tmp_path: Path) -> str:
    return _db(tmp_path / "record.sqlite")[0]


def _book(tmp_path: Path, *, recorded: bool = True, cash: str = "90000") -> str:
    dsn, book = _db(tmp_path / "book.sqlite")
    row = record_portfolio(
        book,
        name="swing-paper",
        mode=TradingMode.PAPER,
        initial_capital=Decimal(100_000),
        inception_date=DAY,
    )
    if recorded:
        position = PositionState(
            position_id=0,
            portfolio_id=int(row.id),
            instrument_id=7,
            side=Side.LONG,
            status=PositionStatus.OPEN,
            quantity=Decimal(100),
            average_entry_price=Decimal(100),
            stop_price=Decimal(92),
            opened_on=DAY,
            initial_stop_price=Decimal(92),
        )
        record_position(
            book,
            position,
            highest_since_entry=Decimal(101),
            sessions_held=1,
            partial_profit_taken=False,
        )
        record_portfolio_snapshot(
            book,
            PortfolioState(
                portfolio_id=int(row.id),
                as_of=dt.datetime.combine(DAY, dt.time(20), tzinfo=dt.UTC),
                cash=Decimal(cash),
                equity=Decimal(101_000),
                positions=(position,),
            ),
            session_date=DAY,
            peak_equity=Decimal(101_000),
        )
        book.add(
            Order(
                portfolio_id=int(row.id),
                instrument_id=8,
                client_order_id="e-8-x",
                broker_order_id="live-shape-000002",
                side="buy",
                order_type="market",
                time_in_force="day",
                status="new",
                quantity=Decimal(10),
                submitted_at=dt.datetime.combine(DAY, dt.time(20), tzinfo=dt.UTC),
                intended_stop_price=Decimal(45),
            )
        )
    book.commit()
    return dsn


def _corpus(tmp_path: Path, claims: dict[int, list[str]]) -> str:
    dsn, corpus = _db(tmp_path / "corpus.sqlite")
    for sid, tickers in claims.items():
        for ticker in tickers:
            corpus.add(
                SymbolAlias(
                    security_id=sid,
                    alias_kind="ticker",
                    alias_value=ticker,
                    valid_from=dt.date(2000, 1, 1),
                    valid_to=None,
                    knowledge_source="test",
                    knowledge_time=dt.datetime(2000, 1, 1, tzinfo=dt.UTC),
                    source="test",
                )
            )
    corpus.commit()
    return dsn


def _forward(tmp_path: Path, closes: dict[int, str]) -> str:
    dsn, forward = _db(tmp_path / "forward.sqlite")
    for instrument_id, close in closes.items():
        forward.add(
            OhlcvBar(
                instrument_id=instrument_id,
                timeframe="1d",
                session_date=DAY,
                event_time=dt.datetime.combine(DAY, dt.time(21), tzinfo=dt.UTC),
                knowledge_time=dt.datetime.combine(
                    DAY + dt.timedelta(days=1), dt.time(3), tzinfo=dt.UTC
                ),
                knowledge_source="vendor_ingest",
                open=Decimal(close),
                high=Decimal(close),
                low=Decimal(close),
                close=Decimal(close),
                volume=Decimal(1),
                quality="ok",
                source="eodhd",
            )
        )
    forward.commit()
    return dsn


def _get(record: str, **inputs: str | None) -> dict:
    app = create_app(record, inputs.get("corpus"), inputs.get("forward"), None, inputs.get("paper"))
    response = TestClient(app).get("/paper")
    return {"status": response.status_code, **response.json()}


def test_without_a_book_the_route_names_the_flag(record: str) -> None:
    got = _get(record)
    assert got["status"] == 501
    assert "--paper" in got["detail"]


def test_a_book_never_recorded_is_not_an_empty_book(record: str, tmp_path: Path) -> None:
    got = _get(record, paper=_book(tmp_path, recorded=False))

    (book,) = got["portfolios"]
    assert book["recorded"] is False
    assert "no session recorded yet" in book["note"]
    assert "holdings" not in book, "no zeros that would read as a book gone flat"


def test_the_book_is_shown_as_recorded_and_marked_at_the_captured_close(
    record: str, tmp_path: Path
) -> None:
    got = _get(
        record,
        paper=_book(tmp_path),
        corpus=_corpus(tmp_path, {7: ["AAA"], 8: ["BBB"]}),
        forward=_forward(tmp_path, {7: "105"}),
    )

    (book,) = got["portfolios"]
    assert book["recorded"] is True
    assert book["last_session"] == str(DAY)
    assert book["equity"] == 101_000
    assert book["return_since_inception"] == pytest.approx(0.01)
    (held,) = book["holdings"]
    assert held["reference"] == "AAA"
    assert held["last_price"] == 105
    assert held["unrealised"] == 500  # (105 - 100) x 100
    assert held["open_risk"] == 1300  # (105 - 92) x 100
    assert [o["reference"] for o in book["in_flight"]] == ["BBB"]
    assert book["in_flight"][0]["intended_stop_price"] == 45
    assert got["not_recorded"] == NOT_RECORDED


def test_a_holding_with_no_captured_price_is_not_shown_at_cost(record: str, tmp_path: Path) -> None:
    got = _get(record, paper=_book(tmp_path))

    (held,) = got["portfolios"][0]["holdings"]
    assert held["last_price"] is None
    assert held["market_value"] is None and held["unrealised"] is None


def test_a_ticker_two_securities_claim_is_not_guessed(record: str, tmp_path: Path) -> None:
    got = _get(record, paper=_book(tmp_path), corpus=_corpus(tmp_path, {7: ["AAA", "ZZZ"]}))

    assert got["portfolios"][0]["holdings"][0]["reference"] == "#7"


def test_every_response_carries_its_caveats(record: str, tmp_path: Path) -> None:
    got = _get(record, paper=_book(tmp_path))

    assert any("Paper, not money" in line for line in got["caveats"])
    assert any("ADR-0040" in line for line in got["caveats"])


def _universe(tmp_path: Path, closes: dict[int, dict[dt.date, str]]) -> str:
    """A forward record holding several stocks over several sessions."""
    dsn, forward = _db(tmp_path / "forward.sqlite")
    for instrument_id, by_day in closes.items():
        for day, close in by_day.items():
            forward.add(
                OhlcvBar(
                    instrument_id=instrument_id,
                    timeframe="1d",
                    session_date=day,
                    event_time=dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC),
                    knowledge_time=dt.datetime.combine(day, dt.time(23), tzinfo=dt.UTC),
                    knowledge_source="vendor_ingest",
                    open=Decimal(close),
                    high=Decimal(close),
                    low=Decimal(close),
                    close=Decimal(close),
                    volume=Decimal(1),
                    quality="ok",
                    source="eodhd",
                )
            )
    forward.commit()
    return dsn


def test_the_return_is_set_beside_holding_every_stock_it_could_pick(
    record: str, tmp_path: Path
) -> None:
    """ADR-0040: nothing found beats holding the stocks, so the book's return
    is never shown without that comparison. Equal dollars in each stock that
    printed on the book's first session; a stock that stops printing stays at
    its last close; one with no first-session close is not bought."""
    later = DAY + dt.timedelta(days=3)  # Monday 30 November
    forward = _universe(
        tmp_path,
        {
            7: {DAY: "100", later: "110"},  # +10%
            8: {DAY: "50"},  # stopped printing: held at 50, 0%
            9: {later: "20"},  # no first-session close: not held
        },
    )
    got = _get(record, paper=_book(tmp_path), forward=forward)

    bench = got["portfolios"][0]["benchmark"]
    assert bench["available"] is True
    assert bench["stocks"] == 2
    assert bench["from_session"] == str(DAY)
    # The book has one recorded session, so the benchmark ends on it too.
    assert bench["return"] == pytest.approx(0.0)
    assert "dividends left out" in bench["note"]


def test_the_benchmark_carries_a_silent_stock_and_averages_the_rest(tmp_path: Path) -> None:
    from sqlalchemy.orm import sessionmaker as make

    from tradeit.api.paper_route import _benchmark

    later = DAY + dt.timedelta(days=3)
    dsn = _universe(tmp_path, {7: {DAY: "100", later: "110"}, 8: {DAY: "50"}})
    with make(bind=create_engine(dsn, future=True))() as forward:
        bench = _benchmark(forward, DAY, [DAY, later])
    assert bench["return"] == pytest.approx(0.05)  # (1.10 + 1.00) / 2 - 1
    assert [p["level"] for p in bench["history"]] == pytest.approx([1.0, 1.05])


def test_no_benchmark_is_invented_without_prices(record: str, tmp_path: Path) -> None:
    book = _book(tmp_path)
    without = _get(record, paper=book)["portfolios"][0]["benchmark"]
    assert without["available"] is False
    assert "no forward record" in without["note"]

    elsewhere = _universe(tmp_path, {7: {DAY - dt.timedelta(days=30): "100"}})
    got = _get(record, paper=book, forward=elsewhere)
    bench = got["portfolios"][0]["benchmark"]
    assert bench["available"] is False
    assert str(DAY) in bench["note"]


def test_the_unproven_caveat_travels_at_the_top(record: str, tmp_path: Path) -> None:
    """It sat in a collapsed footer while the return led the page."""
    got = _get(record, paper=_book(tmp_path))
    assert got["headline_caveat"].startswith("Unproven strategy")


def test_a_book_says_how_many_sessions_it_is_behind(record: str, tmp_path: Path) -> None:
    (book,) = _get(record, paper=_book(tmp_path))["portfolios"]
    assert isinstance(book["sessions_behind"], int)
    assert book["sessions_behind"] >= 0


def test_an_unrecorded_split_is_left_out_not_booked_as_a_loss(tmp_path: Path) -> None:
    """The capture stores raw prints and holds no corporate actions, so a 2-for-1
    arrives as a 50% fall. The paper run refuses such a stock; so does this."""
    from sqlalchemy.orm import sessionmaker as make

    from tradeit.api.paper_route import _benchmark

    later = DAY + dt.timedelta(days=3)
    dsn = _universe(
        tmp_path,
        {7: {DAY: "100", later: "110"}, 8: {DAY: "200", later: "100"}},  # 8 split 2:1
    )
    with make(bind=create_engine(dsn, future=True))() as forward:
        bench = _benchmark(forward, DAY, [DAY, later])
    assert bench["stocks"] == 1
    assert bench["left_out"] == 1
    assert bench["return"] == pytest.approx(0.10)
    assert "price jump" in bench["note"]


def _closed_book(tmp_path: Path, *, with_fills: bool) -> str:
    """One trade, bought at 100 and sold at 110, held two sessions."""
    from tradeit.storage.tables import Execution, PortfolioSnapshot, Position

    dsn, book = _db(tmp_path / "closed.sqlite")
    row = record_portfolio(
        book,
        name="swing-paper",
        mode=TradingMode.PAPER,
        initial_capital=Decimal(100_000),
        inception_date=DAY,
    )
    pid = int(row.id)
    opened, closed = DAY, DAY + dt.timedelta(days=4)
    book.add(
        Position(
            portfolio_id=pid,
            instrument_id=7,
            side="long",
            status="closed",
            quantity=Decimal(10),
            average_entry_price=Decimal(100),
            opened_on=opened,
            closed_on=closed,
            realised_pnl=Decimal(0),  # what the run writes on every close
            sessions_held=2,
        )
    )
    book.add(
        PortfolioSnapshot(
            portfolio_id=pid,
            session_date=closed,
            as_of=dt.datetime.combine(closed, dt.time(20), tzinfo=dt.UTC),
            cash=Decimal(100_098),
            equity=Decimal(100_098),
            peak_equity=Decimal(100_098),
            position_count=0,
        )
    )
    if with_fills:
        for n, (side, day, price, commission) in enumerate(
            (("buy", opened, "100", "1"), ("sell", closed, "110", "1"))
        ):
            order = Order(
                portfolio_id=pid,
                instrument_id=7,
                client_order_id=f"o-{n}",
                broker_order_id=f"live-shape-{n:06d}",
                side=side,
                order_type="market",
                time_in_force="day",
                status="filled",
                quantity=Decimal(10),
                filled_quantity=Decimal(10),
                submitted_at=dt.datetime.combine(day, dt.time(20), tzinfo=dt.UTC),
            )
            book.add(order)
            book.flush()
            book.add(
                Execution(
                    order_id=order.id,
                    portfolio_id=pid,
                    instrument_id=7,
                    side=side,
                    quantity=Decimal(10),
                    price=Decimal(price),
                    commission=Decimal(commission),
                    slippage=Decimal(0),
                    filled_at=dt.datetime.combine(day, dt.time(14), tzinfo=dt.UTC),
                    session_date=day,
                )
            )
    book.commit()
    return dsn


def test_a_closed_trade_reports_what_it_made_from_its_fills(record: str, tmp_path: Path) -> None:
    (book,) = _get(record, paper=_closed_book(tmp_path, with_fills=True))["portfolios"]

    assert book["results_recorded"] is True
    (trade,) = book["closed"]
    assert trade["exit_price"] == 110
    assert trade["gross_pnl"] == 100  # (110 - 100) x 10
    assert trade["costs"] == 2  # a commission each way
    assert trade["net_pnl"] == 98
    assert trade["return_pct"] == pytest.approx(0.10)
    assert trade["sessions_held"] == 2
    assert book["closed_summary"] == {
        "closed": 1,
        "with_result": 1,
        "won": 1,
        "gross_pnl": 100,
        "net_pnl": 98,
    }


def test_a_trade_with_no_fills_has_no_result_not_a_zero(record: str, tmp_path: Path) -> None:
    """`positions.realised_pnl` is 0 on every close; shown, every trade would
    read as breaking even."""
    (book,) = _get(record, paper=_closed_book(tmp_path, with_fills=False))["portfolios"]

    assert book["results_recorded"] is False
    (trade,) = book["closed"]
    assert trade["exit_price"] is None
    assert trade["net_pnl"] is None
    assert book["closed_summary"]["with_result"] == 0
    assert book["closed_summary"]["gross_pnl"] is None


def test_the_stock_page_hears_what_the_book_did_with_the_stock(record: str, tmp_path: Path) -> None:
    app = create_app(record, None, None, None, _book(tmp_path))
    client = TestClient(app)

    held = client.get("/paper/securities/7").json()
    (book,) = held["portfolios"]
    assert book["held"]["quantity"] == 100
    assert book["held"]["opened_on"] == str(DAY)
    assert book["times_closed"] == 0

    untouched = client.get("/paper/securities/12345").json()
    assert untouched["portfolios"][0]["held"] is None
    assert untouched["portfolios"][0]["last_refused"] is None


def test_without_a_book_the_stock_page_is_told_why(record: str) -> None:
    response = TestClient(create_app(record)).get("/paper/securities/7")
    assert response.status_code == 501
