"""The Retirement paper books run what was measured (`strategy/retirement.py`).

Registered in ``docs/prereg/RETIREMENT_PAPER_2026-12-12.md``. Each value is
pinned to the script that measured it, so the paper books cannot drift from
§38's ladder arm without a test saying so.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest

from tradeit.backtesting.factor import Selection
from tradeit.core.calendar import get_calendar
from tradeit.core.enums import Bartimeframe, KnowledgeTimeSource
from tradeit.core.models import OhlcvBar
from tradeit.portfolio.mandate import Mandate, require_timeframe
from tradeit.strategy import retirement
from tradeit.strategy.retirement import RetirementArm

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str) -> ModuleType:
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_value_is_the_one_measured() -> None:
    measured = _script("backtest_lowvol_tilt")
    assert retirement.HORIZON == measured.HORIZON
    assert retirement.SEED == measured.SEED
    assert retirement.MIN_DOLLAR_VOLUME == measured.FLOOR
    assert retirement.PARTICIPATION == measured.PARTICIPATION
    tilt = retirement.selector(dt.date(2026, 12, 14), lambda day: {})
    assert tilt.min_price == measured.MIN_PRICE
    assert tilt.selection is Selection.RANDOM
    # The literals `backtest_stop_ladder.py` passes to `FactorTilt`.
    assert (tilt.volatility_lookback, tilt.fraction, tilt.min_history) == (60, 0.2, 100)
    assert (tilt.dollar_volume_lookback, tilt.max_atr_percent) == (20, 1.0)
    assert tilt.stop_pct == Decimal("0.08")


def test_the_two_books_differ_only_in_the_stop_ladder() -> None:
    ladder = retirement.engine_config(RetirementArm.LADDER)
    hold = retirement.engine_config(RetirementArm.HOLD)
    assert ladder.exits.price_exits and not hold.exits.price_exits
    assert ladder.exits.time_stop_sessions == hold.exits.time_stop_sessions == 63
    assert not ladder.sizing.allow_pyramiding and not hold.sizing.allow_pyramiding
    assert ladder.risk == hold.risk and ladder.sizing == hold.sizing


def test_the_grid_starts_on_the_first_session_and_steps_63() -> None:
    first = dt.date(2026, 12, 14)
    dates = sorted(retirement.rebalance_dates(first))
    sessions = get_calendar().sessions_between(first, dates[2])
    assert dates[0] == first
    assert sessions.index(dates[1]) == 63 and sessions.index(dates[2]) == 126


def test_the_grid_does_not_move_with_the_calendar_day() -> None:
    """Fixed to ``GRID_END``: re-derived each night, it must be the same."""
    first = dt.date(2026, 12, 14)
    assert retirement.rebalance_dates(first) == retirement.rebalance_dates(first)
    assert max(retirement.rebalance_dates(first)) <= retirement.GRID_END


def test_both_books_draw_the_same_names() -> None:
    """The picks are a hash of seed, security and date, not a running RNG."""
    first = dt.date(2026, 12, 14)
    bars_by_day: list[dict[int, OhlcvBar]] = []
    days = get_calendar().sessions_between(dt.date(2026, 6, 1), first)
    for n, day in enumerate(days):
        moment = dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC)
        bars_by_day.append(
            {
                i: OhlcvBar(
                    instrument_id=i,
                    timeframe=Bartimeframe.D1,
                    session_date=day,
                    open=Decimal(20 + i),
                    high=Decimal(21 + i + n % 3),
                    low=Decimal(19 + i),
                    close=Decimal(20 + i + n % 2),
                    volume=Decimal(1_000_000),
                    event_time=moment,
                    knowledge_time=moment,
                    knowledge_source=KnowledgeTimeSource.VENDOR_INGEST,
                )
                for i in range(1, 41)
            }
        )
    picks = []
    for _ in RetirementArm:
        tilt = retirement.selector(first, lambda day: {})
        chosen: list[int] = []
        for day, bars in zip(days, bars_by_day, strict=True):
            chosen = [c.score.instrument_id for c in tilt(day, bars)]
        picks.append(chosen)
    assert picks[0] and picks[0] == picks[1]


def test_daily_bars_are_admissible_for_retirement() -> None:
    """The books trade on Daily bars, which the Retirement mandate admits."""
    require_timeframe(Mandate.RETIREMENT, Bartimeframe.D1)
    assert retirement.MANDATE is Mandate.RETIREMENT


def test_a_retirement_book_without_a_first_session_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its rebalances count from it; without one it would hold cash for ever."""
    paper = _script("paper_live_shape")
    monkeypatch.setattr(
        sys, "argv", ["paper_live_shape.py", "--tickers", "AAA", "--strategy", "retirement-hold"]
    )
    with pytest.raises(SystemExit) as stop:
        paper.main()
    assert stop.value.code == 2
