"""How far behind the market a dated figure is, on the exchange calendar."""

from __future__ import annotations

import datetime as dt

from tradeit.api.freshness import due_sessions_after

SATURDAY_EVENING = dt.datetime(2026, 11, 28, 22, 40, tzinfo=dt.UTC)


def test_thanksgiving_is_not_owed_and_the_half_day_after_it_is() -> None:
    assert due_sessions_after(dt.date(2026, 11, 25), SATURDAY_EVENING) == (1, ["2026-11-27"])


def test_a_session_still_settling_is_not_yet_owed() -> None:
    # Wednesday's close was 21:00 UTC; its bars are not expected before 09:00.
    early = dt.datetime(2026, 11, 26, 8, 0, tzinfo=dt.UTC)
    assert due_sessions_after(dt.date(2026, 11, 24), early) == (0, [])
    later = dt.datetime(2026, 11, 26, 9, 30, tzinfo=dt.UTC)
    assert due_sessions_after(dt.date(2026, 11, 24), later) == (1, ["2026-11-25"])


def test_a_long_gap_is_counted_but_not_listed() -> None:
    count, listed = due_sessions_after(dt.date(2026, 9, 4), SATURDAY_EVENING)
    assert count == 58
    assert listed == []


def test_nothing_after_today_is_owed() -> None:
    assert due_sessions_after(dt.date(2026, 11, 27), SATURDAY_EVENING) == (0, [])
