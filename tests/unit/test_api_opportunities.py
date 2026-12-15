"""``/paper/opportunities``: what each horizon's rule saw, beside what the book did.

Pinned: a book with no reading is not a market with nothing in it; the book's
own action (bought, refused with its reasons, held) travels with the row; the
groups are in the rule's order; volatility is ranked within the universe
rather than against a threshold; and the rule the screen describes is the rule
the nightly run constructs.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api import create_app
from tradeit.api.opportunities_route import FAST_SESSIONS, SLOW_SESSIONS, STOP_PCT
from tradeit.core.enums import PositionStatus, Side, TradingMode
from tradeit.execution.journal import JournalEntryKind, record_entry
from tradeit.observability.portfolio_record import record_portfolio, record_position
from tradeit.portfolio.base import PositionState
from tradeit.storage.tables import Base, Order, RuleObservation
from tradeit.strategy.library import SWING_BASELINE

DAY = dt.date(2026, 11, 27)
REPO = Path(__file__).resolve().parents[2]


def _db(path: Path) -> tuple[str, Session]:
    dsn = f"sqlite:///{path}"
    engine = create_engine(dsn, future=True)
    Base.metadata.create_all(engine)
    return dsn, sessionmaker(bind=engine, future=True)()


def _observe(
    book: Session,
    pid: int,
    instrument_id: int,
    *,
    fast: str | None = "101",
    slow: str | None = "100",
    crossed: bool = False,
    vol: float | None = 0.3,
    held: int = SLOW_SESSIONS,
    excluded: str | None = None,
) -> None:
    book.add(
        RuleObservation(
            portfolio_id=pid,
            session_date=DAY,
            instrument_id=instrument_id,
            sessions_held=held,
            close=Decimal(100),
            fast_mean=None if fast is None else Decimal(fast),
            slow_mean=None if slow is None else Decimal(slow),
            above=None if fast is None or slow is None else Decimal(fast) > Decimal(slow),
            crossed_up=crossed,
            printed=excluded is None,
            volatility_60=vol,
            excluded=excluded,
        )
    )


def _book(tmp_path: Path, *, observed: bool = True) -> str:
    dsn, book = _db(tmp_path / "book.sqlite")
    pid = int(
        record_portfolio(
            book,
            name="swing-paper",
            mode=TradingMode.PAPER,
            initial_capital=Decimal(100_000),
            inception_date=DAY,
        ).id
    )
    if observed:
        _observe(book, pid, 1, fast="101", slow="100", crossed=True, vol=0.2)  # bought
        _observe(book, pid, 2, fast="103", slow="100", crossed=True, vol=0.5)  # refused
        _observe(book, pid, 3, fast="99", slow="100", vol=0.3)  # 1% below
        _observe(book, pid, 4, fast="95", slow="100", vol=0.4)  # 5% below
        _observe(book, pid, 5, fast="110", slow="100", vol=0.1)  # above, held
        _observe(book, pid, 6, fast=None, slow=None, vol=None, held=0, excluded="a 17x move")
        _observe(book, pid, 7, fast=None, slow=None, vol=None, held=120)  # warming
        book.add(
            Order(
                portfolio_id=pid,
                instrument_id=1,
                client_order_id="e-1",
                broker_order_id="live-shape-000001",
                side="buy",
                order_type="market",
                time_in_force="day",
                status="new",
                quantity=Decimal(10),
                submitted_at=dt.datetime.combine(DAY, dt.time(20), tzinfo=dt.UTC),
            )
        )
        record_entry(
            book,
            kind=JournalEntryKind.DECLINED,
            session_date=DAY,
            portfolio_id=pid,
            instrument_id=2,
            summary="declined by risk: portfolio_heat",
            context={"stage": "risk", "reasons": ["portfolio_heat"]},
            author="test",
        )
        record_position(
            book,
            PositionState(
                position_id=0,
                portfolio_id=pid,
                instrument_id=5,
                side=Side.LONG,
                status=PositionStatus.OPEN,
                quantity=Decimal(10),
                average_entry_price=Decimal(90),
                stop_price=Decimal(83),
                opened_on=DAY - dt.timedelta(days=20),
                initial_stop_price=Decimal(83),
            ),
            highest_since_entry=Decimal(100),
            sessions_held=14,
            partial_profit_taken=False,
        )
    book.commit()
    return dsn


def _get(tmp_path: Path, paper: str | None) -> dict:
    record = _db(tmp_path / "record.sqlite")[0]
    response = TestClient(create_app(record, None, None, None, paper)).get("/paper/opportunities")
    return {"status": response.status_code, **response.json()}


def test_without_a_book_the_route_names_the_flag(tmp_path: Path) -> None:
    got = _get(tmp_path, None)
    assert got["status"] == 501
    assert "--paper" in got["detail"]


def test_a_book_with_no_reading_is_not_an_empty_market(tmp_path: Path) -> None:
    (book,) = _get(tmp_path, _book(tmp_path, observed=False))["portfolios"]
    assert book["observed"] is False
    assert "not recorded" in book["note"]
    assert "rows" not in book


def test_rows_come_in_the_rule_s_order_with_what_the_book_did(tmp_path: Path) -> None:
    got = _get(tmp_path, _book(tmp_path))
    (book,) = got["portfolios"]
    assert book["session"] == str(DAY) and book["watched"] == 7
    order = [(r["instrument_id"], r["group"]) for r in book["rows"]]
    # Candidates by how far they cleared the line; the rest nearest first.
    assert order[:5] == [
        (2, "signalled"),
        (1, "signalled"),
        (3, "below"),
        (4, "below"),
        (5, "above"),
    ]
    assert {r["instrument_id"] for r in book["rows"][5:]} == {6, 7}
    rows = {r["instrument_id"]: r for r in book["rows"]}
    assert rows[1]["book"] == {"kind": "bought"}
    assert rows[2]["book"] == {"kind": "refused", "stage": "risk", "reasons": ["portfolio_heat"]}
    assert rows[5]["book"]["kind"] == "held"
    assert rows[3]["gap"] == -0.01
    # Excluded and warming are both "not considered", each with its own why.
    assert rows[6]["excluded"] == "a 17x move"
    assert rows[7]["excluded"] is None and rows[7]["sessions_held"] == 120


def test_volatility_is_a_position_in_the_universe_not_a_threshold(tmp_path: Path) -> None:
    (book,) = _get(tmp_path, _book(tmp_path))["portfolios"]
    rows = {r["instrument_id"]: r for r in book["rows"]}
    # Five readings: 0.1 is quieter than all four others, 0.5 than none.
    assert rows[5]["quieter_than"] == 1.0
    assert rows[2]["quieter_than"] == 0.0
    assert rows[3]["quieter_than"] == 0.5
    assert rows[6]["quieter_than"] is None


def test_every_response_says_the_rule_is_unproven_and_why_other_horizons_are_absent(
    tmp_path: Path,
) -> None:
    got = _get(tmp_path, _book(tmp_path))
    assert "ADR-0040" in got["caveat"]
    # Retirement left this list when it began running (2026-12-15): the list is
    # the horizons nothing serves, and naming a running one there contradicted it.
    assert set(got["horizons"]) == {"day"}


def test_the_rule_described_is_the_rule_the_nightly_run_builds() -> None:
    """The screen and the run read one definition; neither restates the other.

    Was a regex over the run's literal construction until the definition
    existed. The invariant is unchanged: the screen never describes a rule
    nobody runs.
    """
    source = (REPO / "scripts" / "paper_live_shape.py").read_text(encoding="utf-8")
    assert "rule = strategy.rule()" in source and "strategy = SWING_BASELINE" in source
    assert (SWING_BASELINE.entry.fast, SWING_BASELINE.entry.slow) == (FAST_SESSIONS, SLOW_SESSIONS)
    assert float(SWING_BASELINE.stop_pct) == STOP_PCT


def test_the_stock_page_reads_the_same_row_opportunities_shows(tmp_path: Path) -> None:
    """One reading, not two: the stock page filters Opportunities' row rather
    than computing its own, so the two screens cannot disagree."""
    paper = _book(tmp_path)
    record = _db(tmp_path / "record.sqlite")[0]
    client = TestClient(create_app(record, None, None, None, paper))
    (screen,) = client.get("/paper/opportunities").json()["portfolios"]
    rows = {r["instrument_id"]: r for r in screen["rows"]}
    for iid in (2, 3, 5):
        page = client.get(f"/paper/securities/{iid}").json()
        (swing,) = page["horizons"]["portfolios"]
        assert swing["row"] == rows[iid]
        assert swing["session"] == str(DAY) and swing["watched"] == 7
        # What the book did is still there, beside it.
        assert page["portfolios"][0]["name"] == "swing-paper"
    held = client.get("/paper/securities/5").json()
    assert held["horizons"]["portfolios"][0]["row"]["book"]["kind"] == "held"
    assert held["portfolios"][0]["held"] is not None


def test_a_stock_the_rule_does_not_watch_says_so(tmp_path: Path) -> None:
    paper = _book(tmp_path)
    record = _db(tmp_path / "record.sqlite")[0]
    page = TestClient(create_app(record, None, None, None, paper)).get("/paper/securities/999")
    got = page.json()["horizons"]
    (swing,) = got["portfolios"]
    assert swing["observed"] is True and swing["row"] is None and swing["watched"] == 7
    # Retirement left this list when it began running (2026-12-15): the list is
    # the horizons nothing serves, and naming a running one there contradicted it.
    assert set(got["horizons"]) == {"day"}
    assert "ADR-0040" in got["caveat"]


def test_a_book_with_no_reading_says_so_on_the_stock_page(tmp_path: Path) -> None:
    paper = _book(tmp_path, observed=False)
    record = _db(tmp_path / "record.sqlite")[0]
    page = TestClient(create_app(record, None, None, None, paper)).get("/paper/securities/3")
    (swing,) = page.json()["horizons"]["portfolios"]
    assert swing["observed"] is False and "not recorded" in swing["note"]
