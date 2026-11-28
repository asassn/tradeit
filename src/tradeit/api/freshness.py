"""How far behind the market a dated figure is, counted in trading sessions.

**Why sessions and not days.** The dashboard showed a price "as of 2026-09-04"
under a chart axis that said *today*, a plan dated 14 August under the title
"Today's plan", and a capture agent "within the 4-day window" while a whole
trading session had gone uncaptured. Each was a date shown without its age, or
an age measured in calendar days. Calendar days cannot tell a quiet weekend from
a missed Friday; the exchange calendar can.

**When a session counts as due.** A session's close is not its data: the vendor
publishes end-of-day bars some hours later, and the nightly agent asks at 22:10
local time. So a session is counted as *due* only once ``SETTLE`` has passed
since its close. Twelve hours puts a regular close (21:00 UTC) at 09:00 UTC the
next morning, after any US-evening run; an early close settles earlier, as it
should.

Rejected: a fixed "older than N calendar days" rule, which is what the capture
screen used. It calls Monday's missing Friday normal, and Thursday's missing
Wednesday normal too.
"""

from __future__ import annotations

import datetime as dt
import functools

from tradeit.core.calendar import TradingCalendar

__all__ = ["SETTLE", "due_sessions_after"]

#: How long after a session's close its data is expected to exist.
SETTLE = dt.timedelta(hours=12)

#: Beyond this many sessions the list is not built: the caller needs the
#: count, and a book from 2014 is "years behind", not a list of 3,000 dates.
_LIST_LIMIT = 30


@functools.cache
def _calendar() -> TradingCalendar:
    return TradingCalendar()


def due_sessions_after(day: dt.date, now: dt.datetime | None = None) -> tuple[int, list[str]]:
    """Sessions after ``day`` whose data should exist by ``now``.

    Returns the count and, when it is small, the dates themselves, so a screen
    can name the session that was missed rather than only counting it.
    """
    moment = now or dt.datetime.now(dt.UTC)
    cal = _calendar()
    start = day + dt.timedelta(days=1)
    end = moment.date()
    if end < start:
        return 0, []
    due = cal.sessions_between(start, end)
    # Only the newest one or two sessions can still be settling, so the close
    # is looked up for those alone rather than for a decade of dates.
    while due and cal.close_instant(due[-1]) + SETTLE > moment:
        due.pop()
    listed = [s.isoformat() for s in due] if len(due) <= _LIST_LIMIT else []
    return len(due), listed
