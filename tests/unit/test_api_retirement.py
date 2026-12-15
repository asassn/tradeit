"""The Retirement books on Opportunities, Ask, Strategies and the stock page.

Two things these screens must not do, each of which they did or would have done
when the swing book's screens met a second kind of book:

* **show a stop that cannot fire.** The yardstick never sells on price, yet its
  record holds a stop for every purchase, used only to size it, and nightly rows
  in which that stop "moves";
* **answer about one portfolio from another's record.** Each book is its own
  file, and an unknown name must not fall back to the first.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tradeit.api import create_app
from tradeit.core.enums import PositionStatus, TradingMode
from tradeit.execution.journal import JournalEntryKind, record_entry
from tradeit.observability.portfolio_record import record_portfolio
from tradeit.storage.tables import (
    Base,
    Order,
    PortfolioSnapshot,
    Position,
    RuleObservation,
    StopObservation,
)
from tradeit.strategy.retirement import rebalance_dates

LADDER, HOLD = "retirement-ladder-paper", "retirement-hold-paper"
DRAW = dt.date(2026, 12, 14)
NEXT = dt.date(2026, 12, 15)
#: Bought by both; refused by both; never drawn.
BOUGHT, REFUSED, UNDRAWN = 1, 2, 3


def _record(path: Path) -> tuple[str, Session]:
    engine = create_engine(f"sqlite:///{path}", future=True)
    Base.metadata.create_all(engine)
    return f"sqlite:///{path}", Session(engine)


def _journal(book: Session, pid: int, kind: JournalEntryKind, day: dt.date, **kw: Any) -> None:
    record_entry(
        book, kind=kind, session_date=day, portfolio_id=pid, summary="s", author="test", **kw
    )


def _snapshot(book: Session, pid: int, day: dt.date, positions: int) -> None:
    book.add(
        PortfolioSnapshot(
            portfolio_id=pid,
            session_date=day,
            cash=Decimal(90_000),
            equity=Decimal(100_000),
            peak_equity=Decimal(100_000),
            position_count=positions,
            as_of=dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC),
        )
    )


def _book(tmp_path: Path, name: str, *, next_day: bool = True) -> str:
    dsn, book = _record(tmp_path / f"{name}.sqlite")
    pid = int(
        record_portfolio(
            book,
            name=name,
            mode=TradingMode.PAPER,
            initial_capital=Decimal(100_000),
            inception_date=DRAW,
            broker_account_ref="live-shape",
            strategy_id=None,
        ).id
    )
    counts = {"considered": 2, "entered": 1, "exits": 0, "declined": 1}
    _journal(book, pid, JournalEntryKind.DECISION, DRAW, context=counts)
    _journal(
        book,
        pid,
        JournalEntryKind.DECLINED,
        DRAW,
        instrument_id=REFUSED,
        context={"stage": "risk", "reasons": ["max_positions"]},
    )
    _journal(
        book,
        pid,
        JournalEntryKind.ENTRY,
        DRAW,
        instrument_id=BOUGHT,
        context={"side": "buy", "quantity": "96", "entry_price": "100", "stop_price": "92"},
    )
    book.add(
        Order(
            portfolio_id=pid,
            instrument_id=BOUGHT,
            client_order_id="e-1",
            broker_order_id="b-1",
            side="buy",
            order_type="market",
            time_in_force="day",
            status="new",
            quantity=Decimal(96),
            filled_quantity=Decimal(0),
            intended_stop_price=Decimal(92),
            submitted_at=dt.datetime.combine(DRAW, dt.time(20), tzinfo=dt.UTC),
        )
    )
    _snapshot(book, pid, DRAW, 0)
    if next_day:
        quiet = {"considered": 0, "entered": 0, "exits": 0, "declined": 0}
        _journal(book, pid, JournalEntryKind.DECISION, NEXT, context=quiet)
        _snapshot(book, pid, NEXT, 1)
        book.add(
            Position(
                portfolio_id=pid,
                instrument_id=BOUGHT,
                side="long",
                status=str(PositionStatus.OPEN),
                quantity=Decimal(96),
                average_entry_price=Decimal(101),
                stop_price=Decimal(95),
                initial_stop_price=Decimal(92),
                opened_on=NEXT,
                sessions_held=1,
            )
        )
        book.add(
            StopObservation(
                portfolio_id=pid,
                session_date=NEXT,
                instrument_id=BOUGHT,
                side="long",
                last_price=Decimal(110),
                extreme=Decimal(110),
                atr=Decimal(2),
                r_multiple=1.1,
                entry_price=Decimal(101),
                initial_stop=Decimal(92),
                stop_before=Decimal(92),
                stop_after=Decimal(95),
                rung="initial",
                note="n",
                sessions_held=1,
            )
        )
    book.commit()
    book.close()
    return dsn


def _swing(tmp_path: Path) -> str:
    """A swing book that watches every stock here and has done nothing."""
    dsn, book = _record(tmp_path / "swing.sqlite")
    pid = int(
        record_portfolio(
            book,
            name="swing-paper",
            mode=TradingMode.PAPER,
            initial_capital=Decimal(100_000),
            inception_date=DRAW,
            broker_account_ref="live-shape",
            strategy_id=None,
        ).id
    )
    for iid in (BOUGHT, REFUSED, UNDRAWN):
        book.add(
            RuleObservation(
                portfolio_id=pid,
                session_date=DRAW,
                instrument_id=iid,
                sessions_held=200,
                close=Decimal(100),
                fast_mean=Decimal(99),
                slow_mean=Decimal(100),
                above=False,
                crossed_up=False,
                printed=True,
            )
        )
    _journal(book, pid, JournalEntryKind.DECISION, DRAW, context={"considered": 0})
    book.commit()
    book.close()
    return dsn


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    record, session = _record(tmp_path / "record.sqlite")
    session.close()
    return TestClient(
        create_app(
            record,
            None,
            None,
            None,
            _swing(tmp_path),
            more_paper_dsns=[_book(tmp_path, LADDER), _book(tmp_path, HOLD)],
        )
    )


def _ask(client: TestClient, name: str, day: dt.date, iid: int) -> dict[str, Any]:
    query = {"portfolio": name, "session": str(day), "instrument": iid}
    return dict(client.get("/paper/ask/answer", params=query).json())


def _said(answer: dict[str, Any]) -> str:
    return " ".join(s["text"] for s in answer["answer"])


def test_the_last_draw_says_who_was_bought_who_was_not_and_when_the_next_is(
    client: TestClient,
) -> None:
    draws = client.get("/paper/opportunities").json()["retirement"]["portfolios"]
    assert [(d["name"], d["role"]) for d in draws] == [(LADDER, "strategy"), (HOLD, "yardstick")]
    ladder = draws[0]
    assert ladder["drawn_on"] == str(DRAW)
    assert dt.date.fromisoformat(ladder["next_draw"]) in rebalance_dates(DRAW)
    bought, refused = ladder["picks"]
    assert bought["standing"] == {"kind": "held", "since": str(NEXT)}
    assert refused["bought"] is False and refused["reasons"] == ["max_positions"]


def test_a_purchase_is_waiting_only_until_a_later_close_is_recorded(tmp_path: Path) -> None:
    """After one, an order with no holding did not fill; "waiting" would be untrue."""
    from tradeit.api.retirement_route import _standing

    assert _standing((), DRAW, DRAW) == {"kind": "waiting"}
    assert _standing((), DRAW, NEXT) == {"kind": "unfilled"}


def test_ask_says_the_draw_was_chance_and_never_calls_it_a_signal(client: TestClient) -> None:
    answer = _ask(client, LADDER, DRAW, BOUGHT)
    said = _said(answer)
    assert answer["portfolio"] == LADDER
    assert "one of 2 stocks drawn at random" in said
    assert "It set a stop at $92.00" in said
    assert "average" not in said and "signal" not in said
    assert not any("rule saw" in u for u in answer["unknown"]), "it reads no stock nightly"


def test_the_yardstick_is_never_described_as_having_a_stop(client: TestClient) -> None:
    """Its record holds one for every purchase, and moves it every night."""
    said = _said(_ask(client, HOLD, DRAW, BOUGHT))
    assert "It set a stop" not in said and "The stop decided with it" not in said
    assert "no stop-loss" in said

    kept = _said(_ask(client, HOLD, NEXT, BOUGHT))
    assert "stop ladder" not in kept and "no stop-loss" in kept

    def moved(name: str) -> list[str]:
        body = client.get("/paper/changes", params={"portfolio": name}).json()
        (stops,) = [g for g in body["groups"] if g["key"] == "stops"]
        return [i["text"] for i in stops["items"]]

    assert len(moved(LADDER)) == 1, "the same row is a real move where a stop can fire"
    assert moved(HOLD) == []

    flags = {b["name"]: b["price_exits"] for b in client.get("/paper").json()["portfolios"]}
    assert flags == {"swing-paper": True, LADDER: True, HOLD: False}


def test_a_book_that_reads_no_stock_nightly_reports_no_missing_reading(
    client: TestClient,
) -> None:
    body = client.get("/paper/changes", params={"portfolio": LADDER}).json()
    assert body["available"] is True
    assert not any("readings" in u for u in body["unknown"])


def test_a_stock_left_out_of_a_draw_is_not_called_ineligible(client: TestClient) -> None:
    answer = _ask(client, LADDER, DRAW, UNDRAWN)
    assert "was not among the 2 stocks drawn" in _said(answer)
    assert any("qualified for the draw is not recorded" in u for u in answer["unknown"])


def test_each_portfolio_answers_from_its_own_record(client: TestClient) -> None:
    index = client.get("/paper/ask", params={"portfolio": HOLD}).json()
    assert index["portfolio"] == HOLD and index["stocks_are"] == "drawn"
    assert [p["name"] for p in index["portfolios"]] == ["swing-paper", LADDER, HOLD]
    # What it did before what it turned down.
    assert [q["kind"] for q in index["questions"]] == ["bought", "refused"]
    assert client.get("/paper/ask").json()["portfolio"] == "swing-paper"


@pytest.mark.parametrize("path", ["/paper/ask", "/paper/changes", "/paper/ask/answer"])
def test_an_unknown_portfolio_is_not_answered_from_another(client: TestClient, path: str) -> None:
    query = {"portfolio": "nobody", "session": str(DRAW)}
    assert client.get(path, params=query).status_code == 404


def test_the_stock_page_reads_every_portfolio(client: TestClient) -> None:
    page = client.get(f"/paper/securities/{BOUGHT}").json()
    assert [p["name"] for p in page["portfolios"]] == ["swing-paper", LADDER, HOLD]
    reading = page["retirement"]
    assert reading["watched"] is True
    assert [p["pick"]["bought"] for p in reading["portfolios"]] == [True, True]
    other = client.get("/paper/securities/999").json()["retirement"]
    assert other["watched"] is False
    assert [p["pick"] for p in other["portfolios"]] == [None, None]


def test_the_strategy_stands_at_draft_with_its_gate_s_own_answer(client: TestClient) -> None:
    """It runs on paper and nothing has promoted it. The screen says both."""
    body = client.get("/strategies").json()
    (card,) = [s for s in body["strategies"] if s["mandate"] == "retirement"]
    assert card["state"] == "draft" and card["history"] == []
    assert card["in_builder"] is False and card["name"] not in body["versions"]
    gate = card["first_gate"]
    assert gate["passes"] is (gate["findings"] == [])
    assert gate["passes"] or gate["note"], "a failure is explained beside its findings"
    assert {b["name"]: b["sessions_recorded"] for b in card["runs_in"]} == {LADDER: 2, HOLD: 2}
    assert "retirement" not in body["unserved"]


def test_the_card_quotes_what_the_measured_documents_say() -> None:
    """Every figure on the card is in the document it cites."""
    from tradeit.strategy.retirement import STRATEGY

    root = Path(__file__).resolve().parents[2]
    quoted = {
        0: ("+8.16%", "13.76%", "+3.63%", "34.82%"),
        1: ("+3.86%", "12.42%", "+6.36%", "23.68%"),
        2: ("3.77%", "11.42%", "5.48%", "27.15%"),
    }
    for index, figures in quoted.items():
        text = (root / STRATEGY.findings[index].source).read_text(encoding="utf-8")
        for figure in figures:
            assert figure in text
            shown = figure.lstrip("+").rstrip("%")
            assert any(
                f"{form}%" in STRATEGY.findings[index].text
                for form in (shown, f"{Decimal(shown).quantize(Decimal('0.1'), 'ROUND_HALF_UP')}")
            ), figure
