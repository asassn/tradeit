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
