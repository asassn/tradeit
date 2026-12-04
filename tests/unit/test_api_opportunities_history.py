"""Opportunities at an earlier close, and each stock's recorded trail.

Pinned: any recorded close can be read as it stood, with what the book held
*at that close* rather than today; a close that was not recorded is said to be
missing and never answered with the nearest one that was; each row's trail is
the recorded readings up to that close, oldest first and capped at TRAIL, so a
stock's approach to the line can be read; the last earlier signal comes from
the whole record, not only the trail; and nothing after the close viewed leaks
into it.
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
from tradeit.api.opportunities_route import SLOW_SESSIONS, TRAIL, opportunities_payload
from tradeit.core.enums import TradingMode
from tradeit.observability.portfolio_record import record_portfolio
from tradeit.storage.tables import Base, Position, RuleObservation

#: Twelve recorded closes, weekdays from Mon 16 Nov 2026: more than TRAIL.
DAYS = [
    d for d in (dt.date(2026, 11, 16) + dt.timedelta(days=n) for n in range(20)) if d.weekday() < 5
][:12]


def _observe(book: Session, pid: int, iid: int, day: dt.date, fast: str, crossed: bool) -> None:
    book.add(
        RuleObservation(
            portfolio_id=pid,
            session_date=day,
            instrument_id=iid,
            sessions_held=SLOW_SESSIONS,
            close=Decimal(100),
            fast_mean=Decimal(fast),
            slow_mean=Decimal(100),
            above=Decimal(fast) > 100,
            crossed_up=crossed,
            printed=True,
            volatility_60=0.3,
            excluded=None,
        )
    )


def _position(book: Session, pid: int, iid: int, opened: dt.date, closed: dt.date | None) -> None:
    book.add(
        Position(
            portfolio_id=pid,
            instrument_id=iid,
            side="long",
            status="closed" if closed else "open",
            quantity=Decimal(0) if closed else Decimal(10),
            average_entry_price=Decimal(100),
            stop_price=Decimal(92),
            opened_on=opened,
            closed_on=closed,
        )
    )


def _book(path: Path) -> str:
    """Stock 1 closes in on the line a point a close, from 12% below, then
    signals at the last close. Stock 2 signals at close 1, before the trail
    reaches, and stays above. Stock 3 is held from close 4 to close 8; stock 4
    is bought at close 10."""
    dsn = f"sqlite:///{path}"
    engine = create_engine(dsn, future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, future=True)() as book:
        pid = int(
            record_portfolio(
                book,
                name="swing-paper",
                mode=TradingMode.PAPER,
                initial_capital=Decimal(100_000),
                inception_date=DAYS[0],
            ).id
        )
        last = len(DAYS) - 1
        for n, day in enumerate(DAYS):
            _observe(book, pid, 1, day, "101" if n == last else str(88 + n), n == last)
            _observe(book, pid, 2, day, "95" if n < 1 else "104", n == 1)
            _observe(book, pid, 3, day, "105", False)
            _observe(book, pid, 4, day, "105", False)
        _position(book, pid, 3, DAYS[4], DAYS[8])
        _position(book, pid, 4, DAYS[10], None)
        book.commit()
    return dsn


def _at(dsn: str, day: dt.date | None = None) -> dict[str, Any]:
    engine = create_engine(dsn, future=True)
    with sessionmaker(bind=engine, future=True)() as book:
        (got,) = opportunities_payload(book, session=day)["portfolios"]
        return got


def _rows(got: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {r["instrument_id"]: r for r in got["rows"]}


def test_the_trail_is_the_recorded_readings_oldest_first_and_capped(tmp_path: Path) -> None:
    got = _at(_book(tmp_path / "b.sqlite"))
    assert got["latest"] is True and got["record_from"] == str(DAYS[0])
    trail = _rows(got)[1]["trail"]
    assert len(trail) == TRAIL
    assert [t["session"] for t in trail] == [str(d) for d in DAYS[-TRAIL:]]
    # Nearing the line a point a close, then over it: readable from the trail.
    gaps = [t["gap"] for t in trail]
    assert gaps[0] < gaps[-2] < 0 < gaps[-1]
    assert trail[-1]["group"] == "signalled" and trail[-2]["group"] == "below"


def test_the_last_earlier_signal_comes_from_the_whole_record(tmp_path: Path) -> None:
    rows = _rows(_at(_book(tmp_path / "b.sqlite")))
    # Stock 2 signalled at close 1, before its ten-close trail begins.
    assert rows[2]["trail"][0]["session"] > str(DAYS[1])
    assert rows[2]["signalled_before"] == str(DAYS[1])
    # The signal at the close viewed is not an "earlier" one.
    assert rows[1]["signalled_before"] is None


def test_an_earlier_close_reads_as_it_stood_then(tmp_path: Path) -> None:
    dsn = _book(tmp_path / "b.sqlite")
    then = _at(dsn, DAYS[6])
    assert then["session"] == str(DAYS[6]) and then["latest"] is False
    assert then["sessions"][0] == str(DAYS[-1])  # every recorded close is offered
    rows = _rows(then)
    # Held then, sold since; not yet bought then, held now.
    assert rows[3]["book"] == {"kind": "held", "since": str(DAYS[4])}
    assert rows[4]["book"] is None
    # Nothing from after the close viewed: no later reading, no later signal.
    assert rows[1]["trail"][-1]["session"] == str(DAYS[6])
    assert rows[1]["group"] == "below" and rows[1]["signalled_before"] is None
    assert len(rows[1]["trail"]) == 7

    now = _rows(_at(dsn))
    assert now[3]["book"] is None
    assert now[4]["book"] == {"kind": "held", "since": str(DAYS[10])}


def test_a_position_sold_at_an_open_was_not_held_at_that_close(tmp_path: Path) -> None:
    rows = _rows(_at(_book(tmp_path / "b.sqlite"), DAYS[8]))
    assert rows[3]["book"] is None


def test_a_close_not_recorded_is_missing_not_the_nearest(tmp_path: Path) -> None:
    got = _at(_book(tmp_path / "b.sqlite"), dt.date(2026, 11, 21))  # a Saturday
    assert got["observed"] is False and "rows" not in got
    assert "no reading is recorded for 2026-11-21" in got["note"]
    assert str(DAYS[0]) in got["note"] and str(DAYS[-1]) in got["note"]


def test_the_endpoint_takes_the_close(tmp_path: Path) -> None:
    paper = _book(tmp_path / "b.sqlite")
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    client = TestClient(create_app(f"sqlite:///{record}", None, None, None, paper))
    (book,) = client.get("/paper/opportunities", params={"session": str(DAYS[2])}).json()[
        "portfolios"
    ]
    assert book["session"] == str(DAYS[2]) and len(book["sessions"]) == len(DAYS)
