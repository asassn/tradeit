"""What changed at a close, read from the paper book's record.

Pinned: every item names the rows it was read from; a stock whose rule reading
is the same at both closes is not listed, and each kind of change that is
listed says what it was; a sale carries the reason journalled when it was
decided, and says when none was; an order read back after it filled says it
filled rather than "will"; the first close and an unrecorded decision say what
cannot be compared rather than reporting nothing; and the stops' history is
named as unrecorded on every answer, because it is.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api import create_app
from tradeit.api.changes_route import STOPS_NOT_RECORDED, session_changes
from tradeit.api.nightly_text import LastText, nightly_text
from tradeit.core.enums import TradingMode
from tradeit.execution.journal import JournalEntryKind, record_entry
from tradeit.observability.portfolio_record import record_portfolio
from tradeit.storage.tables import (
    Base,
    Execution,
    Order,
    Portfolio,
    PortfolioSnapshot,
    RuleObservation,
)

D1 = dt.date(2026, 11, 30)
D2 = dt.date(2026, 12, 1)
D3 = dt.date(2026, 12, 2)

#: instrument -> (reading at D1, reading at D2), as RuleObservation kwargs.
SAME = {"above": True, "crossed_up": False}
READINGS: dict[int, tuple[dict[str, Any] | None, dict[str, Any] | None]] = {
    1: (SAME, SAME),  # unchanged: must not be listed
    2: ({"above": False, "crossed_up": False}, {"above": True, "crossed_up": True}),  # signal
    3: (SAME, {"above": False, "crossed_up": False}),  # fell back below
    4: (SAME, {**SAME, "excluded": "no price in 30 days"}),  # left out
    5: ({**SAME, "excluded": "too young"}, SAME),  # considered again
    6: (SAME, None),  # no longer watched
    7: (None, SAME),  # newly watched
    8: (SAME, {**SAME, "printed": False}),  # did not trade
    9: ({**SAME, "excluded": "x"}, {**SAME, "excluded": "y"}),  # left out at both
}


def _snapshot(book: Session, pid: int, day: dt.date, equity: int, count: int) -> None:
    book.add(
        PortfolioSnapshot(
            portfolio_id=pid,
            session_date=day,
            as_of=dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC),
            cash=Decimal(equity),
            equity=Decimal(equity),
            position_count=count,
        )
    )


def _observe(book: Session, pid: int, iid: int, day: dt.date, reading: dict[str, Any]) -> None:
    book.add(
        RuleObservation(
            portfolio_id=pid,
            session_date=day,
            instrument_id=iid,
            sessions_held=250,
            close=Decimal(100),
            fast_mean=Decimal(101),
            slow_mean=Decimal(100),
            above=reading["above"],
            crossed_up=reading["crossed_up"],
            printed=reading.get("printed", True),
            volatility_60=0.3,
            excluded=reading.get("excluded"),
        )
    )


def _order(
    book: Session, pid: int, iid: int, side: str, decided: dt.date, filled: dt.date | None
) -> Order:
    order = Order(
        portfolio_id=pid,
        instrument_id=iid,
        client_order_id=f"{side}-{iid}-{decided}",
        broker_order_id=f"b-{iid}-{decided}",
        side=side,
        order_type="market",
        time_in_force="day",
        status="filled" if filled else "new",
        quantity=Decimal(10),
        filled_quantity=Decimal(10) if filled else Decimal(0),
        intended_stop_price=Decimal(92) if side == "buy" else None,
        submitted_at=dt.datetime.combine(decided, dt.time(20), tzinfo=dt.UTC),
    )
    book.add(order)
    book.flush()
    if filled:
        book.add(
            Execution(
                order_id=order.id,
                portfolio_id=pid,
                instrument_id=iid,
                side=side,
                quantity=Decimal(10),
                price=Decimal(90),
                commission=Decimal(1),
                slippage=Decimal(0),
                filled_at=dt.datetime.combine(filled, dt.time(20), tzinfo=dt.UTC),
                session_date=filled,
            )
        )
    return order


def _decision(book: Session, pid: int, day: dt.date) -> None:
    record_entry(
        book,
        kind=JournalEntryKind.DECISION,
        session_date=day,
        portfolio_id=pid,
        summary="decision",
        context={"considered": 0, "entered": 0, "exits": 0, "declined": 0},
        author="test",
    )


@pytest.fixture
def book_path(tmp_path: Path) -> Path:
    """Three closes. At D2: rule readings that differ from D1, a stop-loss sale
    decided (filled D3), a buy decided (filled D3), and a refusal. At D3: an
    unreasoned sale decided and not yet filled, and no rule readings."""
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
                inception_date=D1,
            ).id
        )
        _snapshot(book, pid, D1, 100_000, 1)
        _snapshot(book, pid, D2, 99_000, 1)
        _snapshot(book, pid, D3, 99_500, 1)
        for iid, (before, after) in READINGS.items():
            if before is not None:
                _observe(book, pid, iid, D1, before)
            if after is not None:
                _observe(book, pid, iid, D2, after)
        _decision(book, pid, D1)
        _decision(book, pid, D2)
        _order(book, pid, 20, "sell", D2, D3)
        _order(book, pid, 2, "buy", D2, D3)
        _order(book, pid, 21, "sell", D3, None)
        record_entry(
            book,
            kind=JournalEntryKind.EXIT,
            session_date=D2,
            portfolio_id=pid,
            instrument_id=20,
            summary="sold 10 shares: stop_loss",
            context={"quantity": "10", "reason": "stop_loss"},
            author="test",
        )
        record_entry(
            book,
            kind=JournalEntryKind.DECLINED,
            session_date=D2,
            portfolio_id=pid,
            instrument_id=30,
            summary="declined by risk: portfolio_heat",
            context={"stage": "risk", "reasons": ["portfolio_heat"]},
            author="test",
        )
        book.commit()
    return path


def _changes(path: Path, day: dt.date | None) -> dict[str, Any]:
    engine = create_engine(f"sqlite:///{path}", future=True)
    with sessionmaker(bind=engine, future=True)() as book:
        row = book.query(Portfolio).one()
        return session_changes(book, row, session=day)


def _group(answer: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return next(g["items"] for g in answer["groups"] if g["key"] == key)


def _by_stock(answer: dict[str, Any], key: str) -> dict[int, str]:
    return {i["instrument_id"]: i["text"] for i in _group(answer, key)}


def test_every_item_names_where_it_came_from(book_path: Path) -> None:
    for day in (D2, D3):
        answer = _changes(book_path, day)
        items = [i for g in answer["groups"] for i in g["items"]]
        assert items
        assert all(i["source"].strip() for i in items), items


def test_only_readings_that_changed_are_listed_each_saying_how(book_path: Path) -> None:
    rule = _by_stock(_changes(book_path, D2), "rule")
    # 1 read the same at both closes; 9 was left out at both. Neither changed.
    assert set(rule) == {2, 3, 4, 5, 6, 7, 8}
    assert "signalled" in rule[2]
    assert "fell back below" in rule[3] and "can signal on it again" in rule[3]
    assert "left out at this close: no price in 30 days" in rule[4]
    assert "considered again" in rule[5]
    assert "no longer watched" in rule[6]
    assert "watched from this close" in rule[7]
    assert "did not trade" in rule[8]


def test_a_sale_carries_the_reason_journalled_when_it_was_decided(book_path: Path) -> None:
    filled = _by_stock(_changes(book_path, D3), "filled")
    assert "sold 10 shares at $90.00" in filled[20]
    assert "decided at the Tue 1 Dec close" in filled[20]
    assert "its stop loss was hit" in filled[20]
    # A buy is not given a reason it does not need.
    assert filled[2].endswith("decided at the Tue 1 Dec close.")


def test_an_order_read_back_after_it_filled_says_so(book_path: Path) -> None:
    decided = _by_stock(_changes(book_path, D2), "decided")
    assert decided[2].startswith("#2: decided to buy 10 shares")
    assert "stop $92.00" in decided[2] and "filled Wed 2 Dec" in decided[2]
    pending = _by_stock(_changes(book_path, D3), "decided")
    assert pending[21].startswith("#21: will sell 10 shares at the next open")
    assert "not filled yet" in pending[21]


def test_a_refusal_names_its_stage_and_rule(book_path: Path) -> None:
    refused = _by_stock(_changes(book_path, D2), "refused")
    assert refused[30] == "#30: refused by a risk limit (rule: portfolio_heat)."


def test_value_change_is_against_the_close_before(book_path: Path) -> None:
    answer = _changes(book_path, D3)
    assert answer["previous_session"] == str(D2)
    (value,) = _group(answer, "value")
    assert value["text"].startswith("Equity rose $500.00 (+0.51%) since the Tue 1 Dec close")
    # No forward record attached: the comparison is said to be missing, not zero.
    assert any("holding every stock" in u for u in answer["unknown"])


def test_what_cannot_be_compared_is_said_not_omitted(book_path: Path) -> None:
    first = _changes(book_path, D1)
    assert first["available"] is False and "first recorded close" in first["note"]
    late = _changes(book_path, D3)
    # D3 has no rule readings and no decision row: both are named as gaps.
    assert _group(late, "rule") == []
    assert any("readings for Wed 2 Dec are not recorded" in u for u in late["unknown"])
    assert any("no decision record for Wed 2 Dec" in u for u in late["unknown"])
    assert not _changes(book_path, dt.date(2026, 12, 25))["available"]


def test_a_book_that_never_recorded_its_stops_says_so(book_path: Path) -> None:
    for day in (D2, D3):
        assert STOPS_NOT_RECORDED in _changes(book_path, day)["unknown"]


def test_today_and_ask_carry_it(book_path: Path, tmp_path: Path) -> None:
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    client = TestClient(
        create_app(f"sqlite:///{record}", None, None, None, f"sqlite:///{book_path}")
    )
    (book,) = client.get("/paper").json()["portfolios"]
    assert book["since_last_close"]["session"] == str(D3)
    one = client.get("/paper/changes", params={"session": str(D2)}).json()
    assert one["previous_session"] == str(D1)
    questions = client.get("/paper/ask").json()["changes"]
    # Newest first, and the first close has nothing before it to ask about.
    assert [q["session"] for q in questions] == [str(D3), str(D2)]
    assert questions[0]["text"] == "What changed at the Wed 2 Dec 2026 close?"


def test_without_a_paper_book_it_is_501_by_name(tmp_path: Path) -> None:
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    client = TestClient(create_app(f"sqlite:///{record}", None, None, None, None))
    response = client.get("/paper/changes")
    assert response.status_code == 501 and "no paper book" in response.json()["detail"]


def test_the_nightly_text_tells_the_trades_of_every_close_it_missed(book_path: Path) -> None:
    """Told last at D1, so D3's trades are told along with the move since D1.

    Mutant: read the last close's payload only. The move would then be D3's.
    """
    engine = create_engine(f"sqlite:///{book_path}", future=True)
    with sessionmaker(bind=engine, future=True)() as book:
        text = nightly_text(
            [book],
            corpus=None,
            forward=None,
            last=LastText(sessions={"swing-paper": str(D1)}),
            now=dt.datetime(2026, 12, 3, 3, 15, tzinfo=dt.UTC),
        )
    assert text is not None
    assert "Swing portfolio: down 0.5% over 2 trading days, to $99,500." in text.body
    assert "Bought #2." in text.body
    assert "Sold #20 at $90.00: its stop loss was hit." in text.body
    assert "At the next open: sells #21." in text.body
    assert text.title == f"TradeIt, {D3:%a} {D3.day} {D3:%b} close"
    assert text.covers.sessions == {"swing-paper": str(D3)}
