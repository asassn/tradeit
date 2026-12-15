"""``/paper/ask``: why the book did what it did, from what it recorded.

Pinned: every sentence names the row it came from; a reason that was recorded
is quoted, and one that was not is reported as not recorded rather than
supplied; "nothing happened" is said only for a session whose decision row
exists; and the question list is what happened, newest first.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api import create_app
from tradeit.core.enums import PositionStatus, Side, TradingMode
from tradeit.execution.journal import JournalEntryKind, record_entry
from tradeit.observability.portfolio_record import record_portfolio, record_position
from tradeit.portfolio.base import PositionState
from tradeit.storage.tables import Base, Execution, Order, RuleObservation

BUY_DAY = dt.date(2026, 11, 20)
SELL_DAY = dt.date(2026, 11, 25)
QUIET_DAY = dt.date(2026, 11, 26)
UNRECORDED_DAY = dt.date(2026, 11, 27)


def _decision(book: Session, pid: int, day: dt.date, **context: int) -> None:
    record_entry(
        book,
        kind=JournalEntryKind.DECISION,
        session_date=day,
        portfolio_id=pid,
        summary="decision",
        context={"considered": 0, "entered": 0, "exits": 0, "declined": 0, **context},
        author="test",
    )


def _order(book: Session, pid: int, iid: int, side: str, day: dt.date, n: int) -> Order:
    order = Order(
        portfolio_id=pid,
        instrument_id=iid,
        client_order_id=f"{side[0]}-{iid}-{day}",
        broker_order_id=f"b-{iid}-{day}",
        side=side,
        order_type="market",
        time_in_force="day",
        status="filled",
        quantity=Decimal(n),
        filled_quantity=Decimal(n),
        intended_stop_price=Decimal(92) if side == "buy" else None,
        submitted_at=dt.datetime.combine(day, dt.time(20), tzinfo=dt.UTC),
    )
    book.add(order)
    book.flush()
    book.add(
        Execution(
            order_id=order.id,
            portfolio_id=pid,
            instrument_id=iid,
            side=side,
            quantity=Decimal(n),
            price=Decimal(101) if side == "buy" else Decimal(90),
            commission=Decimal(1),
            slippage=Decimal(0),
            filled_at=dt.datetime.combine(day + dt.timedelta(days=1), dt.time(20), tzinfo=dt.UTC),
            session_date=day + dt.timedelta(days=1),
        )
    )
    return order


def _observe(book: Session, pid: int, iid: int, day: dt.date, *, crossed: bool) -> None:
    book.add(
        RuleObservation(
            portfolio_id=pid,
            session_date=day,
            instrument_id=iid,
            sessions_held=200,
            close=Decimal(100),
            fast_mean=Decimal(101),
            slow_mean=Decimal(100),
            above=True,
            crossed_up=crossed,
            printed=True,
            volatility_60=0.3,
            excluded=None,
        )
    )


def _client(tmp_path: Path, *, reasons: bool) -> TestClient:
    """Stock 1 bought on BUY_DAY and sold on SELL_DAY; stock 2 refused on BUY_DAY.

    ``reasons`` says whether the orders' reasons were journalled -- a book
    written since 2026-11-29 -- or not, as for every book before.
    """
    path = tmp_path / "book.sqlite"
    engine = create_engine(f"sqlite:///{path}", future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, future=True)() as book:
        pid = int(
            record_portfolio(
                book,
                name="swing-paper",
                mode=TradingMode.PAPER,
                initial_capital=Decimal(100_000),
                inception_date=BUY_DAY,
            ).id
        )
        _decision(book, pid, BUY_DAY, considered=2, entered=1, declined=1)
        _decision(book, pid, SELL_DAY, exits=1)
        _decision(book, pid, QUIET_DAY)
        _observe(book, pid, 1, BUY_DAY, crossed=True)
        _observe(book, pid, 3, QUIET_DAY, crossed=False)
        _observe(book, pid, 3, UNRECORDED_DAY, crossed=False)
        _order(book, pid, 1, "buy", BUY_DAY, 10)
        _order(book, pid, 1, "sell", SELL_DAY, 10)
        record_entry(
            book,
            kind=JournalEntryKind.DECLINED,
            session_date=BUY_DAY,
            portfolio_id=pid,
            instrument_id=2,
            summary="declined by risk: portfolio_heat",
            rationale="heat 6.1% would exceed the 6% limit",
            context={"stage": "risk", "reasons": ["portfolio_heat"]},
            author="test",
        )
        if reasons:
            record_entry(
                book,
                kind=JournalEntryKind.ENTRY,
                session_date=BUY_DAY,
                portfolio_id=pid,
                instrument_id=1,
                summary="bought 10 shares: entry_signal",
                rationale="10 shares, bound by risk_per_trade",
                context={"quantity": "10", "entry_price": "100", "stop_price": "92"},
                author="test",
            )
            record_entry(
                book,
                kind=JournalEntryKind.EXIT,
                session_date=SELL_DAY,
                portfolio_id=pid,
                instrument_id=1,
                summary="sold 10 shares: stop_loss",
                rationale="price 90 at or below stop 92",
                context={"quantity": "10", "reason": "stop_loss"},
                author="test",
            )
        record_position(
            book,
            PositionState(
                position_id=0,
                portfolio_id=pid,
                instrument_id=1,
                side=Side.LONG,
                status=PositionStatus.CLOSED,
                quantity=Decimal(10),
                average_entry_price=Decimal(101),
                stop_price=Decimal(92),
                opened_on=BUY_DAY + dt.timedelta(days=1),
                closed_on=SELL_DAY + dt.timedelta(days=1),
            ),
        )
        book.commit()
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    return TestClient(create_app(f"sqlite:///{record}", None, None, None, f"sqlite:///{path}"))


def _ask(client: TestClient, day: dt.date, instrument: int | None = None) -> dict[str, Any]:
    params: dict[str, Any] = {"session": day.isoformat()}
    if instrument is not None:
        params["instrument"] = instrument
    response = client.get("/paper/ask/answer", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _text(answer: dict[str, Any]) -> str:
    return " ".join(s["text"] for s in answer["answer"])


def test_every_sentence_names_where_it_came_from(tmp_path: Path) -> None:
    client = _client(tmp_path, reasons=True)
    for day, iid in [(BUY_DAY, 1), (BUY_DAY, 2), (SELL_DAY, 1), (QUIET_DAY, 3), (BUY_DAY, None)]:
        answer = _ask(client, day, iid)
        assert answer["answer"]
        assert all(s["source"].strip() for s in answer["answer"]), answer


def test_a_recorded_sale_reason_is_quoted(tmp_path: Path) -> None:
    answer = _ask(_client(tmp_path, reasons=True), SELL_DAY, 1)

    assert answer["question"].startswith("Why did it sell")
    assert "its stop loss was hit" in _text(answer)
    assert "price 90 at or below stop 92" in _text(answer)
    assert not any("sold is not recorded" in u for u in answer["unknown"])


def test_an_unrecorded_sale_reason_is_said_to_be_unrecorded(tmp_path: Path) -> None:
    """The record holds the stop and the sale; it does not hold that one caused the other."""
    answer = _ask(_client(tmp_path, reasons=False), SELL_DAY, 1)

    assert any("Why it sold is not recorded" in u for u in answer["unknown"])
    assert "stop loss was hit" not in _text(answer)
    assert "because" not in _text(answer)
    assert "$92.00" in _text(answer)


def test_a_buy_answers_with_the_signal_the_size_and_the_fill(tmp_path: Path) -> None:
    answer = _ask(_client(tmp_path, reasons=True), BUY_DAY, 1)

    text = _text(answer)
    assert "the rule's buy signal" in text
    assert "bound by risk_per_trade" in text
    assert "8.0% under" in text
    assert "filled at $101.00" in text
    assert "considered 2 candidates" in text


def test_a_refusal_names_its_stage_rule_and_words(tmp_path: Path) -> None:
    answer = _ask(_client(tmp_path, reasons=True), BUY_DAY, 2)

    assert answer["question"].startswith("Why did it refuse")
    text = _text(answer)
    assert "a risk limit (rule: portfolio_heat)" in text
    assert "heat 6.1% would exceed the 6% limit" in text


def test_nothing_is_a_recorded_nothing_only_where_the_session_was_recorded(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path, reasons=True)

    quiet = _ask(client, QUIET_DAY, 3)
    assert "a recorded nothing, not a gap" in _text(quiet)
    assert quiet["unknown"] == []

    gap = _ask(client, UNRECORDED_DAY, 3)
    assert "recorded nothing" not in _text(gap)
    assert any("no decision record" in u for u in gap["unknown"])


def test_a_stock_with_no_reading_says_so(tmp_path: Path) -> None:
    answer = _ask(_client(tmp_path, reasons=True), QUIET_DAY, 99)

    assert any("is not recorded" in u for u in answer["unknown"])


def test_the_questions_are_what_happened_newest_first(tmp_path: Path) -> None:
    index = _client(tmp_path, reasons=False).get("/paper/ask").json()

    kinds = [(q["kind"], q["session"], q["instrument_id"]) for q in index["questions"]]
    assert kinds == [
        ("sold", str(SELL_DAY), 1),
        # Within a close, what it did before what it turned down (2026-12-15):
        # a Retirement draw refuses twice as many stocks as it buys.
        ("bought", str(BUY_DAY), 1),
        ("refused", str(BUY_DAY), 2),
    ]
    assert index["latest"] == str(UNRECORDED_DAY)
    assert [s["instrument_id"] for s in index["stocks"]] == [3]


def test_without_a_paper_book_it_is_501_by_name(tmp_path: Path) -> None:
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    client = TestClient(create_app(f"sqlite:///{record}", None, None, None, None))

    assert client.get("/paper/ask").status_code == 501
    assert client.get("/paper/ask/answer", params={"session": "2026-11-27"}).status_code == 501


def test_a_short_is_asked_and_answered_in_a_short_s_words(tmp_path: Path) -> None:
    """Added 2026-12-02 (``docs/SHORT_SIDE_DESIGN.md`` §5). A short is sold short
    and covered, its stop sits over the price, and nothing calls it a buy."""
    path = tmp_path / "book.sqlite"
    engine = create_engine(f"sqlite:///{path}", future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, future=True)() as book:
        pid = int(
            record_portfolio(
                book,
                name="swing-paper",
                mode=TradingMode.PAPER,
                initial_capital=Decimal(100_000),
                inception_date=BUY_DAY,
            ).id
        )
        _decision(book, pid, BUY_DAY, considered=1, entered=1)
        _decision(book, pid, SELL_DAY, exits=1)
        _order(book, pid, 5, "sell_short", BUY_DAY, 10)
        _order(book, pid, 5, "buy_to_cover", SELL_DAY, 10)
        for day, kind, side, extra in (
            (
                BUY_DAY,
                JournalEntryKind.ENTRY,
                "sell_short",
                {"entry_price": "100", "stop_price": "108"},
            ),
            (SELL_DAY, JournalEntryKind.EXIT, "buy_to_cover", {"reason": "stop_loss"}),
        ):
            record_entry(
                book,
                kind=kind,
                session_date=day,
                portfolio_id=pid,
                instrument_id=5,
                summary=side,
                context={"side": side, "quantity": "10", **extra},
                author="test",
            )
        book.commit()
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    client = TestClient(create_app(f"sqlite:///{record}", None, None, None, f"sqlite:///{path}"))

    index = client.get("/paper/ask").json()
    asked = {(q["kind"], q["session"]): q["text"] for q in index["questions"]}
    assert asked[("shorted", str(BUY_DAY))] == "Why did it short #5?"
    assert asked[("covered", str(SELL_DAY))] == "Why did it cover #5?"

    opened = _ask(client, BUY_DAY, 5)
    text = _text(opened)
    assert opened["question"].startswith("Why did it short #5")
    assert "decided to sell short 10 shares" in text
    assert "8.0% over the $100.00 close it priced the short at" in text
    assert "an order to sell short 10 shares" in text
    assert "buy" not in text.replace("buy back", "")

    closed = _ask(client, SELL_DAY, 5)
    assert "decided to buy back 10 shares to cover the short because" in _text(closed)
    assert "buy back 10 shares to cover the short at market" in _text(closed)
