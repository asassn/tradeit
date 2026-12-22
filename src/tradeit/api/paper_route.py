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
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from tradeit.api.announcements_route import book_announcements
from tradeit.api.freshness import due_sessions_after
from tradeit.core.enums import OrderSide, PositionStatus, Side
from tradeit.execution.journal import JournalEntryKind
from tradeit.forward.discontinuity import find_discontinuities
from tradeit.forward.identity import TickerAlias
from tradeit.forward.renames import TickerChangeRefused, admitted_renames, load_changes
from tradeit.research01.industry import holdings_by_industry
from tradeit.storage.tables import (
    Execution,
    JournalEntry,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RiskSnapshot,
)

__all__ = [
    "HEADLINE_CAVEAT",
    "NOT_RECORDED",
    "book_identity",
    "draws_at_random",
    "holding_payload",
    "paper_payload",
    "sells_on_price",
    "tickers_on",
]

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
    "The swing book runs the unvalidated moving-average baseline, and the "
    "Retirement books random picks. No signal in this system has a validated edge "
    "(ADR-0040), so each book is evidence that the machinery operates, not that "
    "it profits.",
)

#: The one caveat shown at the top of the page, next to the book's name.
#: The return figure is the first thing a reader sees, and until 2026-11-28
#: the sentence saying the strategy is unproven sat in a collapsed section at
#: the foot of the page, where nobody reading the figure would find it.
HEADLINE_CAVEAT = "Unproven strategy: this book shows the machinery works, not that it makes money."


@dataclass(frozen=True)
class BookIdentity:
    """What a reader is told a recorded portfolio is, keyed by its record name.

    The record knows a portfolio by a key ("retirement-ladder-paper"); the
    screen must say which horizon it serves and what it does, and the two
    Retirement books must read as a strategy and its yardstick rather than as
    two portfolios with one name. Stated here, beside the payload, so the
    screen restates nothing about a strategy it does not run.
    """

    horizon: str
    title: str
    role: str
    about: str | None = None
    caveat: str | None = None
    #: How it chooses: ``"signal"`` reads every stock at every close;
    #: ``"draw"`` picks at random four times a year and reads nothing between.
    chooses_by: str = "signal"
    #: False for a book that never sells on price. Its record still holds the
    #: stop each purchase was *sized* with, and a screen showing that figure as
    #: a stop would describe a protection the book does not have.
    price_exits: bool = True


#: The books the nightly run keeps (`ops/forward_daily.py`). The swing book's
#: description stays on the screen, which has carried it since 2026-12-08.
BOOKS: dict[str, BookIdentity] = {
    "swing-paper": BookIdentity(horizon="swing", title="Swing portfolio", role="strategy"),
    "retirement-ladder-paper": BookIdentity(
        horizon="retirement",
        title="Retirement portfolio",
        role="strategy",
        about=(
            "Every three months TradeIt picks a random fifth of the stocks it watches, "
            "holds each for up to three months, and protects each with a stop-loss that "
            "rises with the price. The aim is the market's return with smaller falls."
        ),
        caveat=(
            "Random picks, on purpose: no stock-picking signal has passed its tests, so "
            "what this book tests is the stop-loss ladder, not skill at choosing."
        ),
        chooses_by="draw",
    ),
    "retirement-hold-paper": BookIdentity(
        horizon="retirement",
        title="Retirement yardstick",
        role="yardstick",
        about=(
            "The same stocks the Retirement portfolio picks, on the same days, held for "
            "three months with no stop-loss. It is the measure the portfolio is read "
            "against: what the stop-losses add or cost."
        ),
        caveat="A yardstick, not a strategy: it exists to be compared with.",
        chooses_by="draw",
        price_exits=False,
    ),
}


def book_identity(name: str) -> BookIdentity | None:
    """How the screen names a portfolio, or None for one it does not know."""
    return BOOKS.get(name)


def draws_at_random(name: str) -> bool:
    """Whether this book picks by a periodic random draw, not a nightly signal."""
    identity = BOOKS.get(name)
    return identity is not None and identity.chooses_by == "draw"


def sells_on_price(name: str) -> bool:
    """Whether a stop can close this book's holdings. An unknown book: yes."""
    identity = BOOKS.get(name)
    return identity is None or identity.price_exits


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


def tickers_on(corpus: Session | None, ids: list[int], day: dt.date) -> dict[int, str]:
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
    # A rename after the corpus ends replaces the corpus's name from its
    # effective date: the filing says the old ticker stopped, so showing it
    # would label CASK as MGPI. Checked against the corpus as the resolvers do.
    for alias in _renames(corpus):
        if alias.security_id in ids and alias.holds_on(day):
            claims[alias.security_id] = [alias.ticker]
    return {i: names[0] for i, names in claims.items() if len(set(names)) == 1}


def _renames(corpus: Session) -> tuple[TickerAlias, ...]:
    """Admitted renames, or none if the evidence file cannot be used at all."""
    try:
        return admitted_renames(corpus, load_changes())[0]
    except TickerChangeRefused:
        return ()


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


#: What a closed trade carries when its fills were never written.
_NO_RESULT: dict[str, Any] = {
    "exit_price": None,
    "gross_pnl": None,
    "costs": None,
    "net_pnl": None,
    "return_pct": None,
}


def _results(closed: list[Position], fills: Sequence[Execution]) -> dict[int, dict[str, Any]]:
    """What each closed trade made, from the fills the run wrote.

    **Never from ``positions.realised_pnl``**, which the run writes as 0 on
    every close: shown, it would report every trade as breaking even.

    A sell belongs to the position of that instrument it falls inside, and a
    sell on a day one position closed and the next one opened belongs to the
    one that closed. Buys inside the holding are its entries. Without its
    entry fills a trade still has a gross result -- the entry price is on the
    position -- but its costs are unknown and reported as such.

    **A short is the mirror** (``docs/SHORT_SIDE_DESIGN.md`` §5): covers close
    it, short sales open it, and it gains as the price falls. Borrow is in the
    journal (``borrow`` rows), not in these figures, so a short's net here
    leaves it out and says so through ``costs_exclude``.
    """
    by_instrument: dict[int, list[Execution]] = {}
    for fill in fills:
        by_instrument.setdefault(int(fill.instrument_id), []).append(fill)
    out: dict[int, dict[str, Any]] = {}
    for position in closed:
        if position.closed_on is None:
            continue
        instrument = by_instrument.get(int(position.instrument_id), [])
        opened, closed_on = position.opened_on, position.closed_on
        short = position.side == str(Side.SHORT)
        closing, opening = ("buy_to_cover", "sell_short") if short else ("sell", "buy")
        sells = [
            f
            for f in instrument
            if f.side == closing
            and opened <= f.session_date <= closed_on
            and not (f.session_date == opened and _closes_on(closed, position, opened))
        ]
        if not sells:
            continue
        buys = [f for f in instrument if f.side == opening and opened <= f.session_date < closed_on]
        sold = sum((f.quantity for f in sells), Decimal(0))
        exit_price = sum((f.price * f.quantity for f in sells), Decimal(0)) / sold
        sign = -1 if short else 1
        gross = sign * (exit_price - position.average_entry_price) * sold
        costs = sum((f.commission for f in sells + buys), Decimal(0)) if buys else None
        out[int(position.id)] = {
            "exit_price": _f(exit_price),
            "gross_pnl": _f(gross),
            "costs": _f(costs),
            "net_pnl": _f(gross - costs) if costs is not None else None,
            "return_pct": float(sign * (exit_price / position.average_entry_price - 1)),
        }
        if short:
            out[int(position.id)]["costs_exclude"] = "borrow"
    return out


def _closes_on(closed: list[Position], current: Position, day: dt.date) -> bool:
    """Whether another position of the same instrument closed on ``day``."""
    return any(
        p is not current and p.instrument_id == current.instrument_id and p.closed_on == day
        for p in closed
    )


def _closed_summary(closed: list[Position], results: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Counted over every closed trade with a recorded result, not the 20 shown."""
    known = [results[int(p.id)] for p in closed if int(p.id) in results]
    nets = [r["net_pnl"] for r in known if r["net_pnl"] is not None]
    return {
        "closed": len(closed),
        "with_result": len(known),
        "won": sum(1 for r in known if (r["gross_pnl"] or 0) > 0),
        "gross_pnl": sum(r["gross_pnl"] for r in known) if known else None,
        # Only when every known trade's costs are known: a net total over some
        # trades and a gross one over others is neither.
        "net_pnl": sum(nets) if known and len(nets) == len(known) else None,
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
    identity = book_identity(str(row.name))
    base: dict[str, Any] = {
        "name": row.name,
        "mode": row.mode,
        "initial_capital": _f(row.initial_capital),
        "inception_date": str(row.inception_date),
        # Null for a book the screen does not know: shown under its key and
        # grouped under no horizon, never guessed into one.
        "horizon": identity.horizon if identity else None,
        "title": identity.title if identity else None,
        "role": identity.role if identity else None,
        "about": identity.about if identity else None,
        "caveat": identity.caveat if identity else None,
        "price_exits": sells_on_price(str(row.name)),
    }
    if not snapshots:
        # **Never recorded, which is not the same as holding nothing.** A book
        # set up before its first session has no close to report, and a page
        # of zeros would read as a book that traded and went flat.
        return {
            **base,
            "recorded": False,
            "note": (
                f"no session recorded yet. It starts on "
                f"{row.inception_date:%-d %B %Y}; its first results appear after "
                "that evening's run"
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
    names = tickers_on(corpus, ids, day)
    open_rows = [p for p in positions if p.status == str(PositionStatus.OPEN)]
    marks = _marks(forward, [int(p.instrument_id) for p in open_rows], day)

    def label(instrument_id: int) -> str:
        return names.get(instrument_id, f"#{instrument_id}")

    holdings = []
    for p in open_rows:
        mark = marks.get(int(p.instrument_id))
        price = mark[0] if mark else None
        # A short gains as its price falls and is at risk as it rises toward a
        # stop above it (`docs/SHORT_SIDE_DESIGN.md` §5).
        sign = -1 if p.side == str(Side.SHORT) else 1
        holdings.append(
            {
                "instrument_id": int(p.instrument_id),
                "reference": label(int(p.instrument_id)),
                "side": p.side,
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
                    _f(sign * (price - p.average_entry_price) * p.quantity)
                    if price is not None
                    else None
                ),
                "open_risk": (
                    _f(max(sign * (price - p.stop_price), Decimal(0)) * p.quantity)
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

    fills = (
        book.execute(
            select(Execution)
            .where(Execution.portfolio_id == pid)
            .order_by(Execution.session_date, Execution.id)
        )
        .scalars()
        .all()
    )
    closed_rows = [p for p in reversed(positions) if p.status == str(PositionStatus.CLOSED)]
    results = _results(closed_rows, fills)

    initial = row.initial_capital
    behind, missed = due_sessions_after(day)
    first_equity = snapshots[0].equity
    benchmark = _benchmark(forward, snapshots[0].session_date, [s.session_date for s in snapshots])
    # Imported here: changes_route reads this module's benchmark and tickers.
    from tradeit.api.changes_route import session_changes

    since_last = session_changes(book, row, corpus=corpus, benchmark=benchmark)
    opening = (str(OrderSide.BUY), str(OrderSide.SELL_SHORT))
    waiting = [o for o in orders if o.status in ("new", "partially_filled") and o.side in opening]
    concerns = {int(p.instrument_id) for p in open_rows} | {int(o.instrument_id) for o in waiting}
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
        "benchmark": benchmark,
        # What differed from the close before: the first thing read each
        # morning (`tradeit.api.changes_route`).
        "since_last_close": since_last,
        # What the companies it holds, or is about to buy, told the SEC lately.
        "announcements": book_announcements(forward, {i: label(i) for i in sorted(concerns)}),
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
        # Grouped the way the risk check groups them, each with its industry
        # (`tradeit.research01.industry.holdings_by_industry`).
        "industries": holdings_by_industry(
            corpus, holdings, float(last.equity) if last.equity is not None else None, day
        ),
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
                "sessions_held": p.sessions_held,
                **results.get(int(p.id), _NO_RESULT),
            }
            for p in closed_rows[:20]
        ],
        "closed_count": len(closed_rows),
        # Whether this book writes fills at all. False for a book written
        # before 2026-11-28, whose trades have no recorded result: the screen
        # then says "not recorded", never "broke even".
        "results_recorded": bool(fills),
        "closed_summary": _closed_summary(closed_rows, results),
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
    book: Session,
    *,
    corpus: Session | None = None,
    forward: Session | None = None,
    more: Sequence[Session] = (),
) -> dict[str, Any]:
    """Every portfolio in the book, with what it holds and what it has done.

    ``more`` are further book files -- the Retirement books, kept apart from
    the swing book's so one night's refusal cannot touch another's record.
    Their portfolios are listed after the first book's, each carrying its own
    horizon, and **never summed**: three horizons are three questions.
    """
    portfolios = [
        _portfolio(each, row, corpus, forward)
        for each in (book, *more)
        for row in each.execute(select(Portfolio).order_by(Portfolio.id)).scalars().all()
    ]
    return {
        "available": True,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "portfolios": portfolios,
        "not_recorded": NOT_RECORDED,
        "headline_caveat": HEADLINE_CAVEAT,
        "caveats": list(CAVEATS),
    }


def holding_payload(book: Session, security_id: int) -> dict[str, Any]:
    """What each paper portfolio has done with one stock: held, sold, refused.

    For the stock page. A page per stock that said nothing about the portfolio
    answered "is this a great stock", which is the question this system is
    built not to act on; this is the part of the page that answers "what is it
    to this portfolio".

    The book's instrument ids are the corpus's security ids -- the paper run
    reads the capture and the corpus, both keyed that way -- so the stock page's
    id is used as it is.
    """
    out: list[dict[str, Any]] = []
    for row in book.execute(select(Portfolio).order_by(Portfolio.id)).scalars().all():
        pid = int(row.id)
        last = book.execute(
            select(PortfolioSnapshot.session_date)
            .where(PortfolioSnapshot.portfolio_id == pid)
            .order_by(PortfolioSnapshot.session_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        positions = (
            book.execute(
                select(Position)
                .where(Position.portfolio_id == pid, Position.instrument_id == security_id)
                .order_by(Position.opened_on)
            )
            .scalars()
            .all()
        )
        open_ = next((p for p in positions if p.status == str(PositionStatus.OPEN)), None)
        closed = [p for p in positions if p.status == str(PositionStatus.CLOSED)]
        refusal = book.execute(
            select(JournalEntry)
            .where(
                JournalEntry.portfolio_id == pid,
                JournalEntry.instrument_id == security_id,
                JournalEntry.entry_type == str(JournalEntryKind.DECLINED),
            )
            .order_by(JournalEntry.session_date.desc(), JournalEntry.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        identity = book_identity(str(row.name))
        out.append(
            {
                "name": row.name,
                "horizon": identity.horizon if identity else None,
                "title": identity.title if identity else None,
                "price_exits": sells_on_price(str(row.name)),
                "mode": row.mode,
                "last_session": str(last) if last else None,
                "held": (
                    None
                    if open_ is None
                    else {
                        "side": open_.side,
                        "quantity": _f(open_.quantity),
                        "average_entry_price": _f(open_.average_entry_price),
                        "stop_price": _f(open_.stop_price),
                        "opened_on": str(open_.opened_on),
                    }
                ),
                "times_closed": len(closed),
                "last_closed_on": str(closed[-1].closed_on) if closed else None,
                "last_refused": (
                    None
                    if refusal is None
                    else {
                        "session": str(refusal.session_date),
                        "reasons": [str(r) for r in _list((refusal.context or {}).get("reasons"))],
                    }
                ),
            }
        )
    return {"available": True, "security_id": security_id, "portfolios": out}
