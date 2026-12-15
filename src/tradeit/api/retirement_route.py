"""The Retirement books on the screens that were built for the swing book.

Opportunities, Ask and the stock page were written when one paper book existed,
and it decided by reading every stock every night. The Retirement books decide
differently: four times a year they draw a random fifth of the eligible stocks
and look at nothing in between (``tradeit.strategy.retirement``). So there is no
nightly reading to show, no distance to a signal, and no stock that is "close".
What there is, and all of it from the book's own rows, is **the last draw**: who
was drawn, who was bought, who was turned down and by which limit, what became
of each since, and the date of the next one.

**What the record does not hold is said.** A stock that was not drawn may have
been ineligible or merely not picked; the book journals the stocks it
considered and not the rest, so the two cannot be told apart here.

**The next date is the rule's, not a guess**: the same grid the book decides by
(``rebalance_dates``), counted from its recorded first session.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tradeit.api.freshness import due_sessions_after
from tradeit.api.paper_route import book_identity, draws_at_random, tickers_on
from tradeit.core.enums import PositionStatus
from tradeit.execution.journal import JournalEntryKind
from tradeit.storage.tables import JournalEntry, Portfolio, PortfolioSnapshot, Position
from tradeit.strategy.retirement import STRATEGY, rebalance_dates

__all__ = ["draw_days", "next_draw", "retirement_draws", "retirement_reading"]

_CONSIDERED = (str(JournalEntryKind.ENTRY), str(JournalEntryKind.DECLINED))


def draw_days(book: Session, pid: int) -> list[dt.date]:
    """Every recorded session on which the book considered a stock, newest first."""
    return sorted(
        set(
            book.execute(
                select(JournalEntry.session_date)
                .where(
                    JournalEntry.portfolio_id == pid,
                    JournalEntry.entry_type.in_(_CONSIDERED),
                    JournalEntry.instrument_id.is_not(None),
                )
                .distinct()
            ).scalars()
        ),
        reverse=True,
    )


def next_draw(inception: dt.date, after: dt.date) -> dt.date | None:
    """The first draw later than ``after``, from the rule's own grid."""
    return min((d for d in rebalance_dates(inception) if d > after), default=None)


def _standing(
    positions: Sequence[Position], drawn: dt.date, last: dt.date | None
) -> dict[str, Any]:
    """What became of a purchase decided on ``drawn``: it fills the session after."""
    mine = next((p for p in positions if p.opened_on > drawn), None)
    if mine is None:
        # Still to come only until a later session is recorded. After one, an
        # order with no holding did not fill, and "waiting" would be untrue.
        return {"kind": "waiting" if last is None or last <= drawn else "unfilled"}
    if mine.status == str(PositionStatus.OPEN):
        return {"kind": "held", "since": str(mine.opened_on)}
    return {"kind": "sold", "on": str(mine.closed_on) if mine.closed_on else None}


def _picks(
    book: Session, pid: int, day: dt.date, last: dt.date | None, corpus: Session | None
) -> list[dict[str, Any]]:
    entries = (
        book.execute(
            select(JournalEntry)
            .where(
                JournalEntry.portfolio_id == pid,
                JournalEntry.session_date == day,
                JournalEntry.entry_type.in_(_CONSIDERED),
                JournalEntry.instrument_id.is_not(None),
            )
            .order_by(JournalEntry.id)
        )
        .scalars()
        .all()
    )
    ids = sorted({int(e.instrument_id) for e in entries if e.instrument_id is not None})
    names = tickers_on(corpus, ids, day)
    held: dict[int, list[Position]] = {}
    for position in book.execute(
        select(Position).where(Position.portfolio_id == pid).order_by(Position.opened_on)
    ).scalars():
        held.setdefault(int(position.instrument_id), []).append(position)
    out: list[dict[str, Any]] = []
    for entry in entries:
        assert entry.instrument_id is not None
        iid = int(entry.instrument_id)
        context = entry.context or {}
        bought = entry.entry_type == str(JournalEntryKind.ENTRY)
        reasons = context.get("reasons")
        out.append(
            {
                "instrument_id": iid,
                "ticker": names.get(iid),
                "bought": bought,
                "quantity": float(str(context["quantity"])) if context.get("quantity") else None,
                "reasons": [str(r) for r in reasons] if isinstance(reasons, list) else [],
                "standing": _standing(held.get(iid, ()), day, last) if bought else None,
            }
        )
    return sorted(out, key=lambda p: (not p["bought"], p["ticker"] or f"#{p['instrument_id']}"))


def _portfolios(books: Sequence[Session]) -> list[tuple[Session, Portfolio]]:
    return [
        (book, row)
        for book in books
        for row in book.execute(select(Portfolio).order_by(Portfolio.id)).scalars()
        if draws_at_random(str(row.name))
    ]


def _last_session(book: Session, pid: int) -> dt.date | None:
    return book.execute(
        select(PortfolioSnapshot.session_date)
        .where(PortfolioSnapshot.portfolio_id == pid)
        .order_by(PortfolioSnapshot.session_date.desc())
        .limit(1)
    ).scalar_one_or_none()


def _base(row: Portfolio, last: dt.date | None) -> dict[str, Any]:
    identity = book_identity(str(row.name))
    after = last if last is not None else row.inception_date - dt.timedelta(days=1)
    upcoming = next_draw(row.inception_date, after)
    return {
        "name": row.name,
        "title": identity.title if identity else row.name,
        "role": identity.role if identity else None,
        "price_exits": identity.price_exits if identity else True,
        "last_session": str(last) if last else None,
        "sessions_behind": due_sessions_after(last)[0] if last else None,
        "next_draw": str(upcoming) if upcoming else None,
    }


def retirement_draws(books: Sequence[Session], *, corpus: Session | None = None) -> dict[str, Any]:
    """Each Retirement book's last draw, for Opportunities. Empty when none is attached."""
    portfolios: list[dict[str, Any]] = []
    for book, row in _portfolios(books):
        pid = int(row.id)
        days = draw_days(book, pid)
        last = _last_session(book, pid)
        portfolios.append(
            {
                **_base(row, last),
                "draws": len(days),
                "drawn_on": str(days[0]) if days else None,
                "picks": _picks(book, pid, days[0], last, corpus) if days else [],
            }
        )
    return {"rule": STRATEGY.summary, "caveat": STRATEGY.caveat, "portfolios": portfolios}


def retirement_reading(
    books: Sequence[Session], *, instrument_id: int, watched: bool | None = None
) -> dict[str, Any]:
    """The last draw's bearing on one stock, for its page.

    The stock's own row of :func:`retirement_draws`, so the page and
    Opportunities cannot disagree about what happened to it.

    ``watched`` is whether the nightly capture records the stock: both horizons
    draw from that list, so a stock off it can never be drawn. None when no
    swing reading is there to say.
    """
    out: list[dict[str, Any]] = []
    for portfolio in retirement_draws(books)["portfolios"]:
        picks = portfolio.pop("picks")
        out.append(
            {
                **portfolio,
                "considered": len(picks),
                "pick": next((p for p in picks if p["instrument_id"] == instrument_id), None),
            }
        )
    return {
        "rule": STRATEGY.summary,
        "caveat": STRATEGY.caveat,
        "watched": watched,
        "portfolios": out,
    }
