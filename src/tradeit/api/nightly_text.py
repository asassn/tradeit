"""The few lines the owner's phone shows after the nightly run.

Every screen waits to be opened. On 27 November 2026 a whole session went
uncaptured and nothing said so until somebody looked, which is what this is for:
**the failure is the message that matters most, and it goes first.**

**It computes nothing of its own.** Each figure is the Today payload's
(`paper_payload`) and each trade is *Since the last close*'s
(`session_changes`), so the text and the screens cannot disagree. Rejected:
reading the books again here in fewer lines, which would be a second account of
the same night.

**When there is nothing to say it says nothing.** One goes out when a
portfolio has a close the last text did not cover, when a held company has
announced something, or when something went wrong. A weekend is none of those.
One every night regardless was rejected: the ones that say nothing teach the
reader to stop opening the ones that do.

**It covers everything since the last text that was sent**, not since
yesterday. A laptop asleep for two nights catches up in one run, and a summary
of the last close alone would leave out the trades of the one before.

What it cannot say: a machine that is off sends nothing. An evening after a
trading day with no notification is itself the warning, and the runbook says so.
How it reaches the phone is :mod:`tradeit.webpush` and ADR-0043.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tradeit.api.changes_route import session_changes
from tradeit.api.freshness import SETTLE, due_sessions_after
from tradeit.api.paper_route import paper_payload
from tradeit.storage.tables import Portfolio

__all__ = ["DUE_WITHIN", "LastText", "NightlyText", "compose", "nightly_text"]

#: How long after a close the run should hold it. Shorter than the screens'
#: ``SETTLE``, which waits for the next morning so a page opened at dinner does
#: not call a run that has not started yet a failure. This is read *after* that
#: run, about six hours past the close, when a missing session is the news.
DUE_WITHIN = dt.timedelta(hours=5)

#: Above this many, stocks are counted rather than named. A Retirement draw
#: buys a dozen at once, and a text listing them buries the rest.
NAMED_AT_MOST = 5
#: Reporting season can bring a dozen announcements from held stocks in a night.
NEWS_AT_MOST = 8


@dataclass(frozen=True, slots=True)
class LastText:
    """What the last text that was sent covered. Empty before the first."""

    at: dt.datetime | None = None
    #: Portfolio name to the last session it told the owner about.
    sessions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NightlyText:
    #: The line a locked phone shows. A failure takes it over.
    title: str
    body: str
    #: What to remember once, and only once, it has been sent.
    covers: LastText


def _day(value: str) -> str:
    day = dt.date.fromisoformat(value)
    return f"{day:%a} {day.day} {day:%b}"


def _moved(change: float) -> str:
    """``down 1.3%``. A move that rounds to nothing is flat, never ``up 0.0%``."""
    size = f"{abs(change):.1%}"
    return "flat" if size == "0.0%" else f"{'up' if change > 0 else 'down'} {size}"


def _since(portfolio: dict[str, Any], last: LastText) -> tuple[str | None, list[str]]:
    """``(the close to compare with, the closes this text is the first to cover)``."""
    days = [str(point["session"]) for point in portfolio["equity_history"]]
    told = last.sessions.get(str(portfolio["name"]))
    if told in days:
        return told, days[days.index(told) + 1 :]
    # Never texted about: the last close alone, not its whole history.
    return (days[-2] if len(days) > 1 else None), days[-1:]


def _change(points: Sequence[dict[str, Any]], key: str, start: str, end: str) -> float | None:
    values = {str(point["session"]): point[key] for point in points}
    first, final = values.get(start), values.get(end)
    return None if not first or final is None else float(final / first - 1)


def _named(tickers: Sequence[str], verb: str) -> str:
    if len(tickers) > NAMED_AT_MOST:
        return f"{verb} {len(tickers)} stocks"
    return f"{verb} {', '.join(tickers)}"


def _trades(filled: Sequence[dict[str, Any]]) -> list[str]:
    """What was bought, named or counted; then each sale with its price and reason."""
    opened = [t["reference"] for t in filled if t["side"] in ("buy", "sell_short")]
    closed = [t for t in filled if t["side"] in ("sell", "buy_to_cover")]
    lines = [_named(opened, "Bought") + "."] if opened else []
    if len(closed) > NAMED_AT_MOST:
        lines.append(f"Sold {len(closed)} stocks. The reasons are in TradeIt.")
        return lines
    for trade in closed:
        why = f": {trade['why']}" if trade["why"] else ""
        lines.append(f"Sold {trade['reference']} at ${trade['price']:,.2f}{why}.")
    return lines


def _portfolio_lines(
    portfolio: dict[str, Any], filled: Sequence[dict[str, Any]], last: LastText
) -> list[str]:
    start, covered = _since(portfolio, last)
    end = str(portfolio["last_session"])
    name = str(portfolio["title"] or portfolio["name"])
    equity = f"${portfolio['equity']:,.0f}"
    change = _change(portfolio["equity_history"], "equity", start, end) if start else None
    if change is None or start is None:
        lines = [f"{name}: {equity} at its first close."]
    else:
        over = f" over {len(covered)} trading days" if len(covered) > 1 else ""
        lines = [f"{name}: {_moved(change)}{over}, to {equity}."]
        held = _change(portfolio["benchmark"].get("history") or [], "level", start, end)
        # Left out when it is not known, rather than shown as flat. The figure
        # above it must not be read as good or bad without it, so say so.
        lines.append(
            f"Holding every stock it picks from: {_moved(held)}."
            if held is not None
            else "No comparison with holding every stock tonight."
        )
    lines += _trades(filled)
    waiting = [o["reference"] for o in portfolio["in_flight"] if o["side"] in ("buy", "sell_short")]
    leaving = [
        o["reference"] for o in portfolio["in_flight"] if o["side"] not in ("buy", "sell_short")
    ]
    planned = [
        _named(names, verb) for names, verb in ((waiting, "buys"), (leaving, "sells")) if names
    ]
    if planned:
        lines.append(f"At the next open: {' and '.join(planned)}.")
    return lines


def _news(portfolios: Sequence[dict[str, Any]], last: LastText, now: dt.datetime) -> list[str]:
    """Announcements first seen since the last text, each once however many hold it."""
    after = last.at or now - dt.timedelta(days=1)
    found: dict[str, str] = {}
    for portfolio in portfolios:
        for item in portfolio["announcements"].get("items") or []:
            if dt.datetime.fromisoformat(item["first_seen_at"]) > after:
                found[item["url"]] = f"{item['reference']}: {'; '.join(item['says'])}."
    lines = sorted(found.values())
    if len(lines) > NEWS_AT_MOST:
        rest = len(lines) - NEWS_AT_MOST
        lines = [*lines[:NEWS_AT_MOST], f"And {rest} more, in TradeIt."]
    return lines


def _behind(portfolios: Sequence[dict[str, Any]], now: dt.datetime) -> list[str]:
    """A portfolio the night did not bring up to date, whatever stopped it.

    Judged by the result, not by which step complained. The steps swallow their
    own failures on purpose, so that none costs a capture, and a list of the
    ones known to fail would miss the next one that does.
    """
    out = []
    for portfolio in portfolios:
        day = str(portfolio["last_session"])
        # `due_sessions_after` waits ``SETTLE`` past a close; ask it from later.
        behind, _ = due_sessions_after(dt.date.fromisoformat(day), now + SETTLE - DUE_WITHIN)
        if behind:
            out.append(
                f"{portfolio['title'] or portfolio['name']} was not updated: it is "
                f"{behind} trading day{'' if behind == 1 else 's'} behind, at {_day(day)}."
            )
    return out


def compose(
    portfolios: Sequence[dict[str, Any]],
    filled: dict[str, list[dict[str, Any]]],
    *,
    last: LastText,
    problems: Sequence[str] = (),
    now: dt.datetime,
) -> NightlyText | None:
    """The text for tonight, or ``None`` when there is nothing to tell."""
    recorded = [p for p in portfolios if p.get("recorded")]
    # The yardstick exists to be compared with and is not a portfolio to follow
    # night by night; it is still checked for having been updated.
    told = [p for p in recorded if p["role"] != "yardstick"]
    wrong = [*problems, *_behind(recorded, now)]
    unchecked = sorted({s for p in told for s in p["announcements"].get("unchecked") or []})
    if unchecked:
        wrong.append(f"The SEC has not answered for two days {_named(unchecked, 'about')}.")
    fresh = [p for p in told if _since(p, last)[1]]
    news = _news(told, last, now)
    if not (wrong or fresh or news):
        return None

    newest = max((str(p["last_session"]) for p in told), default=None)
    title = "TradeIt" + (f", {_day(newest)} close" if newest else "")
    parts = []
    if wrong:
        title = "Something went wrong with TradeIt"
        parts.append("\n".join(wrong))
    parts += ["\n".join(_portfolio_lines(p, filled.get(str(p["name"]), []), last)) for p in fresh]
    if news:
        parts.append("\n".join(["News from companies held or being bought", *news]))
    return NightlyText(
        title=title,
        body="\n\n".join(parts),
        covers=LastText(
            at=now,
            sessions=last.sessions | {str(p["name"]): str(p["last_session"]) for p in told},
        ),
    )


def nightly_text(
    books: Sequence[Session],
    *,
    corpus: Session | None,
    forward: Session | None,
    last: LastText,
    problems: Sequence[str] = (),
    now: dt.datetime | None = None,
) -> NightlyText | None:
    """Read the books and write tonight's text. Reads only."""
    moment = now or dt.datetime.now(dt.UTC)
    portfolios: list[dict[str, Any]] = []
    filled: dict[str, list[dict[str, Any]]] = {}
    for book in books:
        shown = paper_payload(book, corpus=corpus, forward=forward)["portfolios"]
        portfolios += shown
        rows = {str(r.name): r for r in book.execute(select(Portfolio)).scalars()}
        for portfolio in shown:
            if not portfolio.get("recorded"):
                continue
            trades = filled.setdefault(str(portfolio["name"]), [])
            for day in _since(portfolio, last)[1]:
                changes = session_changes(
                    book,
                    rows[str(portfolio["name"])],
                    session=dt.date.fromisoformat(day),
                    corpus=corpus,
                    benchmark=portfolio["benchmark"],
                )
                for group in changes.get("groups") or []:
                    trades += [i["trade"] for i in group["items"] if group["key"] == "filled"]
    return compose(portfolios, filled, last=last, problems=problems, now=moment)
