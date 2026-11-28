"""``/paper``: the paper book, as the nightly run left it.

**This is what the dashboard opens on.** ``/plan`` answers "what would this
portfolio do" for holdings an operator *declares*; this answers "what does the
paper book hold and what has it done", from the book the nightly run *records*
(`ops/forward_daily.py`, since 2026-11-28). The first is a hypothesis about a
portfolio; this is the portfolio.

Everything here is read from three files and computed from nothing else:

* **the book** (``paper_swing.sqlite``) — cash, equity, positions, orders, the
  risk snapshot, each as the run wrote it at a close;
* **the forward record**, optionally — the closing price each holding was last
  captured at, so a holding is shown at a price rather than at cost;
* **the corpus**, optionally — the ticker each instrument held *on that
  session*, resolved per date. Two securities claiming one ticker shows the id,
  not a guess.

**What the book refused is shown beside what it bought.** Since 2026-11-28
the run journals every candidate it turned down -- by the ranker, a risk rule,
the sizer, or rounding to zero shares -- and one ``decision`` row per session
whatever it declined. A screen showing only purchases looks the same whether
the limits work or not. A book written before then has no ``decision`` rows,
and the page says the refusals were not recorded rather than that there were
none.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from tradeit.api.freshness import due_sessions_after
from tradeit.core.enums import PositionStatus
from tradeit.execution.journal import JournalEntryKind
from tradeit.forward.discontinuity import find_discontinuities
from tradeit.storage.tables import (
    JournalEntry,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RiskSnapshot,
)

__all__ = ["HEADLINE_CAVEAT", "NOT_RECORDED", "paper_payload"]

#: Carried on every response. See the module docstring.
NOT_RECORDED = (
    "What this book refused was not recorded: it was written before the nightly run "
    "began journalling the candidates it turned down (2026-11-28), so this page cannot "
    "tell a session that refused nothing from one whose refusals were never written."
)

#: How many recent sessions' decisions and refusals the screen carries.
RECENT_SESSIONS = 10

#: Beside the numbers, never in a footnote.
CAVEATS = (
    "Paper, not money: a simulated venue with the same costs and fills the "
    "backtests use. Nothing here can place a real order.",
    "The strategy is the unvalidated moving-average baseline. No signal in this "
    "system has a validated edge (ADR-0040), so the book is evidence that the "
    "machinery operates, not that it profits.",
)

#: The one caveat shown at the top of the page, next to the book's name.
#: The return figure is the first thing a reader sees, and until 2026-11-28
#: the sentence saying the strategy is unproven sat in a collapsed section at
#: the foot of the page, where nobody reading the figure would find it.
HEADLINE_CAVEAT = "Unproven strategy: this book shows the machinery works, not that it makes money."

_TICKERS = text(
    "select security_id, alias_value from symbol_aliases where alias_kind = 'ticker' "
    "and security_id in :ids and valid_from <= :d and (valid_to is null or valid_to > :d)"
)
_MARKS = text(
    "select instrument_id, session_date, close, knowledge_time from ohlcv_bars "
    "where timeframe = '1d' and instrument_id in :ids and session_date <= :d "
    "order by instrument_id, session_date, knowledge_time"
)


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _f(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _tickers(corpus: Session | None, ids: list[int], day: dt.date) -> dict[int, str]:
    """Each instrument's ticker on ``day``; an ambiguous one is left out."""
    if corpus is None or not ids:
        return {}
    claims: dict[int, list[str]] = {}
    rows = corpus.execute(
        _TICKERS.bindparams(bindparam("ids", value=ids, expanding=True)),
        {"d": day.isoformat()},
    ).all()
    for security_id, ticker in rows:
        claims.setdefault(int(security_id), []).append(str(ticker))
    return {i: names[0] for i, names in claims.items() if len(set(names)) == 1}


def _marks(
    forward: Session | None, ids: list[int], day: dt.date
) -> dict[int, tuple[Decimal, dt.date]]:
    """The last close captured on or before ``day``, latest revision, per instrument."""
    if forward is None or not ids:
        return {}
    out: dict[int, tuple[Decimal, dt.date]] = {}
    rows = forward.execute(
        _MARKS.bindparams(bindparam("ids", value=ids, expanding=True)),
        {"d": day.isoformat()},
    ).all()
    for instrument_id, session_date, close, _ in rows:
        # Ordered by session then revision, so the last row written wins.
        out[int(instrument_id)] = (
            Decimal(str(close)),
            dt.date.fromisoformat(str(session_date)[:10]),
        )
    return out


_UNIVERSE_CLOSES = text(
    "select instrument_id, session_date, close from ohlcv_bars "
    "where timeframe = '1d' and session_date >= :first and session_date <= :last "
    "order by instrument_id, session_date, knowledge_time"
)


class _Close(NamedTuple):
    instrument_id: int
    session_date: dt.date
    close: Decimal


def _benchmark(forward: Session | None, first: dt.date, sessions: list[dt.date]) -> dict[str, Any]:
    """Equal-weight buy-and-hold of every stock the book could have picked.

    **The comparison the book's return needs, and the one the research asked.**
    145 trials found nothing that beat simply holding the stocks (ADR-0040), so
    a return shown without that comparison invites exactly the conclusion the
    research ruled out. The universe is the forward record's: the paper run
    reads its prices from the same capture, so the benchmark holds the same
    stocks at the same closes the book was offered.

    Bought at the close of the book's first recorded session, the first close
    it could act on, in equal dollars, and never rebalanced. A stock that stops
    printing is held at its last close. Price return only: dividends are left
    out.

    **A stock with an unexplained jump is left out, as the book leaves it out.**
    The capture stores raw prints and holds no corporate actions, so a 2-for-1
    split arrives as a 50% fall. The paper run refuses any security with a
    session-to-session move of at least ``DISCONTINUITY_RATIO``
    (`tradeit.forward.paper_data`); the benchmark applies the same rule, so it
    neither books a split as a loss nor holds a stock the book could not pick.
    The count left out is reported. A split smaller than the ratio (a 3-for-2)
    still gets through, on both sides alike -- CLAUDE.md limitation (3).

    Rejected: an index fund. The capture holds none, buying one would be a
    purchase, and an index of other stocks answers a different question from
    "was picking among these better than holding all of them".

    Fails closed. No forward record, or no captured close on the first session,
    returns the reason rather than a number.
    """
    if forward is None:
        return {"available": False, "note": "no forward record attached, so no prices to hold"}
    last = sessions[-1]
    rows = forward.execute(
        _UNIVERSE_CLOSES, {"first": first.isoformat(), "last": last.isoformat()}
    ).all()
    series: dict[int, dict[dt.date, float]] = {}
    for instrument_id, session_date, close in rows:
        # Ordered by revision, so the latest one written wins.
        series.setdefault(int(instrument_id), {})[dt.date.fromisoformat(str(session_date)[:10])] = (
            float(close)
        )
    priced = {i: closes for i, closes in series.items() if closes.get(first, 0) > 0}
    jumped = {
        finding.instrument_id
        for finding in find_discontinuities(
            _Close(i, day, Decimal(str(close)))
            for i, closes in priced.items()
            for day, close in closes.items()
        )
    }
    held = {i: closes for i, closes in priced.items() if i not in jumped}
    if not held:
        return {
            "available": False,
            "note": f"the forward record has no closing prices for {first}, so nothing to hold",
        }
    # Each stock's value relative to its first close, carried forward over
    # sessions it did not print.
    levels: list[float] = []
    carried = {i: 1.0 for i in held}
    for day in sessions:
        for i, closes in held.items():
            if day in closes:
                carried[i] = closes[day] / closes[first]
        levels.append(sum(carried.values()) / len(carried))
    return {
        "available": True,
        "stocks": len(held),
        "left_out": len(jumped),
        "from_session": str(first),
        "return": levels[-1] - 1,
        "history": [
            {"session": str(day), "level": level}
            for day, level in zip(sessions, levels, strict=True)
        ],
        "note": (
            f"{len(held)} stocks bought in equal amounts at the {first} close and held; "
            "price return, dividends left out"
            + (
                f"; {len(jumped)} left out for a price jump the record cannot explain "
                "(an unrecorded split looks like one), as the book leaves them out"
                if jumped
                else ""
            )
        ),
    }


def _portfolio(
    book: Session, row: Portfolio, corpus: Session | None, forward: Session | None
) -> dict[str, Any]:
    pid = int(row.id)
    snapshots = (
        book.execute(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == pid)
            .order_by(PortfolioSnapshot.session_date)
        )
        .scalars()
        .all()
    )
    base: dict[str, Any] = {
        "name": row.name,
        "mode": row.mode,
        "initial_capital": _f(row.initial_capital),
        "inception_date": str(row.inception_date),
    }
    if not snapshots:
        # **Never recorded, which is not the same as holding nothing.** A book
        # set up before its first session has no close to report, and a page
        # of zeros would read as a book that traded and went flat.
        return {
            **base,
            "recorded": False,
            "note": (
                f"no session recorded yet. The book decides from {row.inception_date}; "
                "the first close appears after the nightly run that captures it"
            ),
        }
    last = snapshots[-1]
    day = last.session_date

    positions = (
        book.execute(select(Position).where(Position.portfolio_id == pid).order_by(Position.id))
        .scalars()
        .all()
    )
    orders = (
        book.execute(select(Order).where(Order.portfolio_id == pid).order_by(Order.id))
        .scalars()
        .all()
    )
    risk = book.execute(
        select(RiskSnapshot)
        .where(RiskSnapshot.portfolio_id == pid)
        .order_by(RiskSnapshot.session_date.desc())
        .limit(1)
    ).scalar_one_or_none()

    journal = (
        book.execute(
            select(JournalEntry)
            .where(
                JournalEntry.portfolio_id == pid,
                JournalEntry.entry_type.in_(
                    (str(JournalEntryKind.DECISION), str(JournalEntryKind.DECLINED))
                ),
            )
            .order_by(JournalEntry.session_date, JournalEntry.id)
        )
        .scalars()
        .all()
    )
    decisions = [j for j in journal if j.entry_type == str(JournalEntryKind.DECISION)]
    recent_days = sorted({j.session_date for j in decisions})[-RECENT_SESSIONS:]
    declined_rows = [
        j
        for j in journal
        if j.entry_type == str(JournalEntryKind.DECLINED) and j.session_date in recent_days
    ]

    ids = sorted(
        {int(p.instrument_id) for p in positions}
        | {int(o.instrument_id) for o in orders}
        | {int(j.instrument_id) for j in declined_rows if j.instrument_id is not None}
    )
    names = _tickers(corpus, ids, day)
    open_rows = [p for p in positions if p.status == str(PositionStatus.OPEN)]
    marks = _marks(forward, [int(p.instrument_id) for p in open_rows], day)

    def label(instrument_id: int) -> str:
        return names.get(instrument_id, f"#{instrument_id}")

    holdings = []
    for p in open_rows:
        mark = marks.get(int(p.instrument_id))
        price = mark[0] if mark else None
        holdings.append(
            {
                "instrument_id": int(p.instrument_id),
                "reference": label(int(p.instrument_id)),
                "quantity": _f(p.quantity),
                "average_entry_price": _f(p.average_entry_price),
                "stop_price": _f(p.stop_price),
                "initial_stop_price": _f(p.initial_stop_price),
                "opened_on": str(p.opened_on),
                "sessions_held": p.sessions_held,
                "highest_since_entry": _f(p.highest_since_entry),
                # Null, never cost, when nothing was captured: a holding shown
                # at its entry price reads as flat, which is a claim.
                "last_price": _f(price),
                "marked_on": str(mark[1]) if mark else None,
                "market_value": _f(price * p.quantity) if price is not None else None,
                "unrealised": (
                    _f((price - p.average_entry_price) * p.quantity) if price is not None else None
                ),
                "open_risk": (
                    _f(max(price - p.stop_price, Decimal(0)) * p.quantity)
                    if price is not None and p.stop_price is not None
                    else None
                ),
            }
        )

    def order(o: Order) -> dict[str, Any]:
        return {
            "client_order_id": o.client_order_id,
            "instrument_id": int(o.instrument_id),
            "reference": label(int(o.instrument_id)),
            "side": o.side,
            "quantity": _f(o.quantity),
            "filled_quantity": _f(o.filled_quantity),
            "status": o.status,
            "decided_on": str(o.submitted_at.date()) if o.submitted_at else None,
            "intended_stop_price": _f(o.intended_stop_price),
        }

    initial = row.initial_capital
    behind, missed = due_sessions_after(day)
    first_equity = snapshots[0].equity
    return {
        **base,
        "recorded": True,
        # How many trading sessions have closed since this book's last one.
        # The screen is titled "Today"; a book that is not current says so.
        "sessions_behind": behind,
        "missed_sessions": missed,
        # From the first recorded close, the same starting point as the
        # benchmark, so the two numbers are measured over the same window.
        "return_since_first_session": (
            float(last.equity / first_equity - 1) if first_equity and first_equity > 0 else None
        ),
        "benchmark": _benchmark(
            forward, snapshots[0].session_date, [s.session_date for s in snapshots]
        ),
        "first_session": str(snapshots[0].session_date),
        "last_session": str(day),
        "sessions_recorded": len(snapshots),
        "cash": _f(last.cash),
        "equity": _f(last.equity),
        "peak_equity": _f(last.peak_equity),
        "drawdown_pct": last.drawdown_pct,
        "return_since_inception": (
            float(last.equity / initial - 1) if initial and initial > 0 else None
        ),
        "position_count": last.position_count,
        "risk": (
            None
            if risk is None
            else {
                "heat_pct": risk.heat_pct,
                "gross_exposure_pct": risk.gross_exposure_pct,
                "largest_position_pct": risk.largest_position_pct,
                "limit_breaches": list(risk.limit_breaches or []),
            }
        ),
        "equity_history": [
            {"session": str(s.session_date), "equity": _f(s.equity)} for s in snapshots
        ],
        "holdings": holdings,
        "in_flight": [order(o) for o in orders if o.status in ("new", "partially_filled")],
        # Most recent first, bounded: the screen is about now, and the full
        # history is one query away in the book itself.
        "recent_orders": [order(o) for o in reversed(orders[-20:])],
        "closed": [
            {
                "instrument_id": int(p.instrument_id),
                "reference": label(int(p.instrument_id)),
                "opened_on": str(p.opened_on),
                "closed_on": str(p.closed_on) if p.closed_on else None,
                "quantity": _f(p.quantity),
                "average_entry_price": _f(p.average_entry_price),
            }
            for p in reversed(positions)
            if p.status == str(PositionStatus.CLOSED)
        ][:20],
        # False for a book written before refusals were journalled; the
        # screen then says "not recorded" rather than "none".
        "refusals_recorded": bool(decisions),
        "decisions": [
            {
                "session": str(j.session_date),
                "summary": j.summary,
                "declined": int(str((j.context or {}).get("declined", 0) or 0)),
                "undecided": (j.context or {}).get("undecided"),
            }
            for j in reversed(decisions[-RECENT_SESSIONS:])
        ],
        "refused": [
            {
                "session": str(j.session_date),
                "instrument_id": j.instrument_id,
                "reference": label(int(j.instrument_id)) if j.instrument_id is not None else "—",
                "stage": (j.context or {}).get("stage"),
                "reasons": [str(r) for r in _list((j.context or {}).get("reasons"))],
                "detail": j.rationale,
            }
            for j in reversed(declined_rows)
        ],
        "marks_from": "forward record" if forward is not None else None,
        "names_from": "corpus" if corpus is not None else None,
    }


def paper_payload(
    book: Session, *, corpus: Session | None = None, forward: Session | None = None
) -> dict[str, Any]:
    """Every portfolio in the book, with what it holds and what it has done."""
    rows = book.execute(select(Portfolio).order_by(Portfolio.id)).scalars().all()
    return {
        "available": True,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "portfolios": [_portfolio(book, row, corpus, forward) for row in rows],
        "not_recorded": NOT_RECORDED,
        "headline_caveat": HEADLINE_CAVEAT,
        "caveats": list(CAVEATS),
    }
