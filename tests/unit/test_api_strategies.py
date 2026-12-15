"""``/strategies``: each strategy with its stage, the first gate checked now,
where it runs, and what the builder cannot do yet."""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from tradeit.api import create_app
from tradeit.core.enums import TradingMode
from tradeit.observability.portfolio_record import record_portfolio, record_portfolio_snapshot
from tradeit.portfolio.base import PortfolioState
from tradeit.storage.tables import Base
from tradeit.strategy.library import SWING_BASELINE

DAY = dt.date(2026, 11, 27)


def _db(path: Path) -> tuple[str, Session]:
    dsn = f"sqlite:///{path}"
    engine = create_engine(dsn, future=True)
    Base.metadata.create_all(engine)
    return dsn, sessionmaker(bind=engine, future=True)()


def _get(tmp_path: Path, paper: str | None = None) -> dict:
    record = _db(tmp_path / "record.sqlite")[0]
    response = TestClient(create_app(record, None, None, None, paper)).get("/strategies")
    assert response.status_code == 200
    return response.json()


def _book(tmp_path: Path) -> str:
    dsn, book = _db(tmp_path / "book.sqlite")
    row = record_portfolio(
        book,
        name="swing-paper",
        mode=TradingMode.PAPER,
        initial_capital=Decimal(100_000),
        inception_date=DAY,
    )
    record_portfolio_snapshot(
        book,
        PortfolioState(
            portfolio_id=int(row.id),
            as_of=dt.datetime.combine(DAY, dt.time(20), tzinfo=dt.UTC),
            cash=Decimal(100_000),
            equity=Decimal(100_500),
            positions=(),
        ),
        session_date=DAY,
        peak_equity=Decimal(100_500),
    )
    book.commit()
    return dsn


def test_needs_nothing_attached_and_says_where_it_stands(tmp_path: Path) -> None:
    s = _get(tmp_path)["strategies"][0]
    assert s["name"] == "ma_cross_baseline" and s["mandate"] == "swing"
    assert s["state"] == "validated"
    assert [r["current"] for r in s["ladder"]].count(True) == 1
    assert s["ladder"][1]["current"] and s["ladder"][-1]["label"] == "Live"
    assert s["next"]["state"] == "backtesting"
    assert [h["citation"] for h in s["history"]] == [SWING_BASELINE.promotions[0][1]]
    assert s["runs_in"] == [{"name": "swing-paper", "title": "Swing portfolio", "attached": False}]


def test_the_first_gate_is_the_validator_s_own_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measured, not declared, in both directions.

    Version 1 failed: its engine settings enabled a 4-hour timeframe the swing
    horizon does not admit. Version 2 (2026-11-29) removed it and passes. What
    this protects is that the screen shows the validator's answer -- passing
    with no findings, or failing with each one -- so a definition that fails is
    still built here and must still be shown failing.
    """
    gate = _get(tmp_path)["strategies"][0]["first_gate"]
    assert gate == {"passes": True, "findings": []}

    from tradeit.api import strategies_route

    failing = dataclasses.replace(SWING_BASELINE, intraday_enabled=("15m", "1h", "4h"))
    monkeypatch.setattr(strategies_route, "LIBRARY", (failing,))
    gate = _get(tmp_path)["strategies"][0]["first_gate"]
    assert gate["passes"] is False
    assert [f["subject"] for f in gate["findings"]] == ["timeframes.intraday_enabled/4h"]


def test_a_running_book_reports_how_far_it_has_got(tmp_path: Path) -> None:
    (book,) = _get(tmp_path, _book(tmp_path))["strategies"][0]["runs_in"]
    assert book["sessions_recorded"] == 1 and book["last_session"] == str(DAY)
    assert book["equity"] == 100_500 and book["initial_capital"] == 100_000


def test_evidence_carries_its_caveat_and_the_builder_s_gaps_are_stated(tmp_path: Path) -> None:
    got = _get(tmp_path)
    findings = got["strategies"][0]["findings"]
    assert any(f["caveat"] and "split" in f["caveat"] for f in findings)
    assert got["not_built"] and set(got["unserved"]) == {"day"}
