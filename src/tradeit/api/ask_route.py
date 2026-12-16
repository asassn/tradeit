"""Ask: why the paper book did what it did, answered from what it recorded.

**Every sentence in an answer cites the row it was read from**, and a question
the record cannot answer gets "not recorded" with the reason, never a likely
story. That is the whole specification the roadmap gives the assistant
(Phase 10): it "explains decisions the system actually made -- it never
invents a reason. If the system cannot reconstruct why something happened,
the correct answer is that it cannot, and the assistant says so."

What it reads, all from the paper book the nightly run writes:

* ``rule_observations`` -- what the swing rule held for the stock at that
  close: the two averages, whether it crossed, or why it was not considered;
* ``journal_entries`` -- the session's ``decision`` row, each refusal
  (``declined``, with stage and reasons), and since 2026-11-29 each order's
  reason (``entry``/``exit``, written by ``record_decision``);
* ``orders`` and ``executions`` -- what was sent, and what it filled at;
* ``positions`` -- what the book held on that date.

**Absence is read carefully.** "No order and no refusal" means the book did
nothing only for a session whose ``decision`` row exists; without one the
same absence is a gap, and the answer says so. A sale decided before
2026-11-29 has an order and no reason, and the answer states the stop the
position carried and the close that session -- both recorded -- without
saying the one caused the other.

**Rejected: a language model writing the answers.** It would cost money per
question and send the book off this machine, both of which need the owner's
approval; and prose generated from a record is exactly where an invented
rationale would enter, which is the one thing this screen must not do. The
questions are therefore the ones the record can answer -- the things that
happened, and any watched stock on any recorded session -- rather than free
text. A model could later *word* these cited answers; it should never be the
source of one.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tradeit.api.paper_route import book_identity, draws_at_random, sells_on_price, tickers_on
from tradeit.execution.journal import JournalEntryKind
from tradeit.storage.tables import (
    Execution,
    JournalEntry,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RuleObservation,
)
from tradeit.strategy import retirement
from tradeit.strategy.library import SWING_BASELINE

__all__ = ["CAVEAT", "EXIT_WORDS", "REASONS_FROM", "STAGE_WORDS", "ask_answer", "ask_index"]

#: The first session whose orders carry their reason in the journal.
REASONS_FROM = dt.date(2026, 11, 29)

#: How many recorded sessions the question list reaches back over.
RECENT_SESSIONS = 10

CAVEAT = (
    "These are the book's own records, quoted. They explain what it did, not "
    "whether it was right: the strategy is unproven (ADR-0040)."
)

FAST = SWING_BASELINE.entry.fast
SLOW = SWING_BASELINE.entry.slow

#: The stop ladder's exit reasons (``ExitReason``), in words.
EXIT_WORDS = {
    "stop_loss": "its stop loss was hit",
    "trailing_stop": "its trailing stop was hit",
    # The breakeven rung, labelled `trailing_stop` until 2026-12-05.
    "breakeven_stop": "its stop, raised to the price it was bought at, was hit",
    "time_stop": "it reached the longest the strategy holds a position",
    "partial_profit": "the strategy takes part of a profit at that point",
    "target_reached": "it reached its price target",
    "risk_limit": "a risk limit required it",
    "signal_reversal": "the rule's signal reversed",
}

#: The four stages that can refuse a candidate (``live_shape.Declined``).
STAGE_WORDS = {
    "ranker": "the portfolio-fit check, which limits crowding into one sector or "
    "closely related stocks",
    "risk": "a risk limit",
    "sizing": "sizing, which found no worthwhile size",
    "rounding": "rounding: the size it could afford was under one share",
}

#: Order sides, in the words a question and an answer use. A long is bought
#: and sold; a short is sold short and covered (SHORT_SIDE_DESIGN.md §5).
_OPENING = ("buy", "sell_short")
_KIND = {"buy": "bought", "sell": "sold", "sell_short": "shorted", "buy_to_cover": "covered"}
_ORDER_VERB = {
    "buy": "buy",
    "sell": "sell",
    "sell_short": "sell short",
    "buy_to_cover": "buy back",
}

_ACTS = (
    str(JournalEntryKind.ENTRY),
    str(JournalEntryKind.EXIT),
    str(JournalEntryKind.DECLINED),
)


def _day(value: dt.date | str | None) -> str:
    """A date as the screens write it ("Fri 20 Nov 2026"), not as ISO."""
    if value is None:
        return "an unrecorded date"
    day = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    return f"{day:%a} {day.day} {day:%b %Y}"


def _money(value: Any) -> str:
    return f"${Decimal(str(value)):,.2f}"


def _shares(value: Any) -> str:
    """The count with its unit: ``15 shares``, ``1 share``."""
    number = Decimal(str(value))
    count = f"{number:,.0f}" if number == number.to_integral_value() else f"{number:,}"
    return f"{count} share{'' if number == 1 else 's'}"


def _count(n: object, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _say(text: str, source: str) -> dict[str, str]:
    return {"text": text, "source": source}


def _portfolio(book: Session, name: str | None) -> Portfolio | None:
    query = select(Portfolio).order_by(Portfolio.id)
    if name is not None:
        query = query.where(Portfolio.name == name)
    return book.execute(query.limit(1)).scalar_one_or_none()


def _journal(book: Session, pid: int, days: list[dt.date]) -> list[JournalEntry]:
    if not days:
        return []
    return list(
        book.execute(
            select(JournalEntry)
            .where(JournalEntry.portfolio_id == pid, JournalEntry.session_date.in_(days))
            .order_by(JournalEntry.id)
        )
        .scalars()
        .all()
    )


def _decided_on(order: Order) -> dt.date | None:
    """The session an order was decided at: it is stamped at that close."""
    return order.submitted_at.date() if order.submitted_at is not None else None


def _drawn(book: Session, pid: int) -> list[int]:
    """Every stock a drawing book has ever considered or held.

    It writes no nightly readings, so "the stocks it watches" is empty for it
    and the form would have refused every ticker.
    """
    considered = book.execute(
        select(JournalEntry.instrument_id)
        .where(
            JournalEntry.portfolio_id == pid,
            JournalEntry.entry_type.in_(_ACTS),
            JournalEntry.instrument_id.is_not(None),
        )
        .distinct()
    ).scalars()
    held = book.execute(
        select(Position.instrument_id).where(Position.portfolio_id == pid).distinct()
    ).scalars()
    return sorted({int(i) for i in considered if i is not None} | {int(i) for i in held})


def _draw_sentences(
    row: Portfolio,
    session: dt.date,
    name: str,
    considered: bool,
    decision: JournalEntry | None,
) -> tuple[list[dict[str, str]], list[str]]:
    """How a drawing book came to consider a stock at one close, or not to.

    Said from its own journal (a stock it considered has an entry or a refusal)
    and the decision row's count. A close with neither is not called a quiet
    day: without a decision row nothing says whether it drew.
    """
    if decision is None:
        return [], []
    source = f"the decision record for {_day(session)} (journal entry {decision.id})"
    drew = int(str((decision.context or {}).get("considered", 0) or 0))
    upcoming = min(
        (d for d in retirement.rebalance_dates(row.inception_date) if d > session), default=None
    )
    after = f" The next draw after it was set for {_day(upcoming)}." if upcoming else ""
    if considered:
        return [
            _say(
                f"It was one of {_count(drew, 'stock')} drawn at random at the {_day(session)} "
                "close. This portfolio does not judge stocks: every "
                f"{retirement.HORIZON} trading days it draws a fifth of those that qualify.",
                f"{source}, and the strategy's definition",
            )
        ], []
    if drew:
        return [
            _say(
                f"{name} was not among the {_count(drew, 'stock')} drawn at random at the "
                f"{_day(session)} close.",
                source,
            )
        ], [
            f"Whether {name} qualified for the draw is not recorded, so a stock left out cannot "
            "be told from one that was simply not picked."
        ]
    return [
        _say(
            f"It considered no new stock at the {_day(session)} close: it draws only every "
            f"{retirement.HORIZON} trading days.{after}",
            f"{source}, and the strategy's definition",
        )
    ], []


def _sessions(book: Session, pid: int) -> list[dt.date]:
    """Every session the book has a decision or a rule reading for, newest first."""
    decided = book.execute(
        select(JournalEntry.session_date)
        .where(
            JournalEntry.portfolio_id == pid,
            JournalEntry.entry_type == str(JournalEntryKind.DECISION),
        )
        .distinct()
    ).scalars()
    observed = book.execute(
        select(RuleObservation.session_date).where(RuleObservation.portfolio_id == pid).distinct()
    ).scalars()
    return sorted(set(decided) | set(observed), reverse=True)


def ask_index(
    book: Session, *, corpus: Session | None = None, portfolio: str | None = None
) -> dict[str, Any]:
    """The questions the record can answer: what happened, and what it watched."""
    row = _portfolio(book, portfolio)
    base: dict[str, Any] = {"available": True, "caveat": CAVEAT}
    if row is None:
        return {**base, "portfolio": None, "note": "the paper book holds no portfolio"}
    pid = int(row.id)
    sessions = _sessions(book, pid)
    recent = sessions[:RECENT_SESSIONS]
    journal = _journal(book, pid, recent)
    orders = [
        o
        for o in book.execute(select(Order).where(Order.portfolio_id == pid)).scalars().all()
        if _decided_on(o) in recent
    ]
    latest = sessions[0] if sessions else None
    watched = (
        sorted(
            int(i)
            for i in book.execute(
                select(RuleObservation.instrument_id).where(
                    RuleObservation.portfolio_id == pid, RuleObservation.session_date == latest
                )
            ).scalars()
        )
        if latest is not None
        else []
    )
    draws = draws_at_random(str(row.name))
    if draws:
        watched = _drawn(book, pid)
    ids = sorted(
        set(watched)
        | {int(j.instrument_id) for j in journal if j.instrument_id is not None}
        | {int(o.instrument_id) for o in orders}
    )
    names = tickers_on(corpus, ids, latest) if latest is not None else {}

    def label(iid: int) -> str:
        return names.get(iid, f"#{iid}")

    questions: list[dict[str, Any]] = []
    seen: set[tuple[str, dt.date, int]] = set()
    for entry in journal:
        if entry.entry_type not in _ACTS or entry.instrument_id is None:
            continue
        side = (entry.context or {}).get("side")
        if entry.entry_type == str(JournalEntryKind.DECLINED):
            kind = "refused"
        elif side in _KIND:
            kind = _KIND[str(side)]
        else:
            kind = "bought" if entry.entry_type == str(JournalEntryKind.ENTRY) else "sold"
        seen.add((kind, entry.session_date, int(entry.instrument_id)))
    for order in orders:
        day = _decided_on(order)
        assert day is not None  # filtered on it above
        seen.add((_KIND.get(order.side, "sold"), day, int(order.instrument_id)))
    verbs = {"bought": "buy", "sold": "sell", "shorted": "short", "covered": "cover"}
    verbs["refused"] = "refuse"
    # Newest close first, and within one what the book did before what it
    # turned down: a draw refuses twice as many stocks as it buys, and the
    # page opens on the first question here.
    for kind, day, iid in sorted(
        seen, key=lambda k: (-k[1].toordinal(), k[0] == "refused", k[0], label(k[2]))
    ):
        questions.append(
            {
                "kind": kind,
                "session": str(day),
                "instrument_id": iid,
                "ticker": names.get(iid),
                "text": f"Why did it {verbs[kind]} {label(iid)}?",
            }
        )
    # "What changed?" for each recorded close that has one before it, newest
    # first: answered by `tradeit.api.changes_route` from the two snapshots.
    closes = sorted(
        book.execute(
            select(PortfolioSnapshot.session_date).where(PortfolioSnapshot.portfolio_id == pid)
        ).scalars(),
        reverse=True,
    )[: RECENT_SESSIONS + 1]
    changed = [
        {
            "kind": "changed",
            "session": str(day),
            "instrument_id": None,
            "ticker": None,
            "text": f"What changed at the {_day(day)} close?",
        }
        for day in closes[:-1]
    ]
    identity = book_identity(str(row.name))
    return {
        **base,
        "portfolio": row.name,
        "title": identity.title if identity else None,
        # What ``stocks`` lists: every one the rule reads nightly, or, for a
        # book that draws, only those it has ever drawn.
        "stocks_are": "drawn" if draws else "watched",
        "sessions": [str(d) for d in sessions],
        "changes": changed,
        "latest": str(latest) if latest is not None else None,
        "questions": questions,
        "stocks": [{"instrument_id": i, "ticker": names.get(i)} for i in watched],
    }


def _rule_sentence(o: RuleObservation, day: dt.date) -> dict[str, str]:
    source = f"the rule's reading at the {_day(day)} close"
    if o.excluded is not None:
        return _say(f"The rule did not consider it at the {_day(day)} close: {o.excluded}.", source)
    if not o.printed:
        return _say(
            f"It did not trade at the {_day(day)} close, so the rule had no new price for it.",
            source,
        )
    if o.sessions_held < SLOW or o.fast_mean is None or o.slow_mean is None:
        return _say(
            f"The rule had {o.sessions_held} sessions of its prices, short of the {SLOW} "
            f"its {SLOW}-day average needs, so it could not signal.",
            source,
        )
    gap = float(o.fast_mean / o.slow_mean - 1)
    side = "above" if gap >= 0 else "below"
    head = (
        f"At the {_day(day)} close it was {_money(o.close)}. Its {FAST}-day average "
        f"({_money(o.fast_mean)}) was {abs(gap):.1%} {side} its {SLOW}-day average "
        f"({_money(o.slow_mean)})."
    )
    if o.crossed_up:
        tail = (
            " The shorter average crossed above the longer one that session: the rule's buy signal."
        )
    elif o.above:
        tail = (
            " It was already above, so there was no new signal: the rule buys only on the crossing."
        )
    else:
        tail = " Below, so the rule did not signal."
    return _say(head + tail, source)


def _decision_sentence(entry: JournalEntry) -> dict[str, str]:
    context = entry.context or {}
    source = f"the decision record for {_day(entry.session_date)} (journal entry {entry.id})"
    if context.get("undecided"):
        return _say(f"That session the book decided nothing: {context['undecided']}.", source)
    return _say(
        f"That session the book considered "
        # "Opened" and "closed", not "bought" and "sold": the decision row
        # counts entries and exits of either side, and a short is opened by a
        # sale (SHORT_SIDE_DESIGN.md §5).
        f"{_count(context.get('considered', 0), 'candidate')}, opened "
        f"{context.get('entered', 0)}, closed {context.get('exits', 0)} and refused "
        f"{context.get('declined', 0)}.",
        source,
    )


def _act_sentences(entry: JournalEntry, price_exits: bool = True) -> list[dict[str, str]]:
    context = entry.context or {}
    source = f"journal entry {entry.id}"
    words = f" In its own words: “{entry.rationale}”." if entry.rationale else ""
    short = context.get("side") in ("sell_short", "buy_to_cover")
    if entry.entry_type == str(JournalEntryKind.ENTRY):
        act = "sell short" if short else "buy"
        out = [
            _say(
                f"The book decided to {act} {_shares(context.get('quantity'))}.{words}",
                source,
            )
        ]
        entry_price, stop = context.get("entry_price"), context.get("stop_price")
        if entry_price is not None and stop is not None:
            # A short's stop sits above the price it was sold at.
            gap = abs(1 - Decimal(str(stop)) / Decimal(str(entry_price)))
            if not price_exits:
                # The stop in its record sized the purchase and nothing more.
                # "It set a stop at $59.33" would describe a protection this
                # book does not have.
                out.append(
                    _say(
                        f"It sized the purchase as if it would sell {gap:.1%} lower, at "
                        f"{_money(stop)}, so that it buys what the portfolio it is compared "
                        "with buys. It has no stop-loss: it sells only when its time is up.",
                        f"{source}, and the strategy's definition",
                    )
                )
                return out
            out.append(
                _say(
                    f"It set a stop at {_money(stop)}, {gap:.1%} "
                    f"{'over' if short else 'under'} the {_money(entry_price)} close it "
                    f"priced the {'short' if short else 'buy'} at.",
                    source,
                )
            )
        return out
    if entry.entry_type == str(JournalEntryKind.EXIT):
        reason = str(context.get("reason", ""))
        why = EXIT_WORDS.get(reason, reason.replace("_", " "))
        act = "buy back" if short else "sell"
        cover = " to cover the short" if short else ""
        return [
            _say(
                f"The book decided to {act} {_shares(context.get('quantity'))}{cover} "
                f"because {why}.{words}",
                source,
            )
        ]
    stage = str(context.get("stage", ""))
    reasons = context.get("reasons")
    named = ", ".join(str(r) for r in reasons) if isinstance(reasons, list) and reasons else ""
    return [
        _say(
            f"It was a candidate, and the book refused it at {STAGE_WORDS.get(stage, stage)}"
            + (f" (rule: {named})" if named else "")
            + f".{words}",
            source,
        )
    ]


def _order_sentence(
    order: Order, fills: list[Execution], price_exits: bool = True
) -> dict[str, str]:
    day = _decided_on(order)
    verb = _ORDER_VERB.get(order.side, order.side.replace("_", " "))
    text = (
        f"It sent an order to {verb} {_shares(order.quantity)}"
        f"{' to cover the short' if order.side == 'buy_to_cover' else ''} at market "
        f"after the {_day(day)} close."
    )
    if fills:
        quantity = sum((Decimal(str(f.quantity)) for f in fills), Decimal(0))
        price = sum((Decimal(str(f.price)) * Decimal(str(f.quantity)) for f in fills), Decimal(0))
        commission = sum((Decimal(str(f.commission)) for f in fills), Decimal(0))
        text += (
            f" It filled at {_money(price / quantity)} on {_day(fills[-1].session_date)}, "
            f"with {_money(commission)} in costs."
        )
        source = f"order {order.id}, fill{'s' if len(fills) > 1 else ''} " + ", ".join(
            str(f.id) for f in fills
        )
    else:
        text += f" It has not filled (status: {order.status})."
        source = f"order {order.id}"
    if price_exits and order.side in _OPENING and order.intended_stop_price is not None:
        text += f" The stop decided with it: {_money(order.intended_stop_price)}."
    return _say(text, source)


def ask_answer(
    book: Session,
    *,
    session: dt.date,
    instrument_id: int | None = None,
    corpus: Session | None = None,
    portfolio: str | None = None,
) -> dict[str, Any]:
    """The book's own account of one stock at one close, or of one whole session."""
    row = _portfolio(book, portfolio)
    if row is None:
        return {
            "available": True,
            "caveat": CAVEAT,
            "question": None,
            "answer": [],
            "unknown": ["The paper book holds no portfolio, so there is nothing to explain."],
        }
    pid = int(row.id)
    draws = draws_at_random(str(row.name))
    price_exits = sells_on_price(str(row.name))
    journal = _journal(book, pid, [session])
    decision = next((j for j in journal if j.entry_type == str(JournalEntryKind.DECISION)), None)
    orders = [
        o
        for o in book.execute(select(Order).where(Order.portfolio_id == pid)).scalars().all()
        if _decided_on(o) == session
        and (instrument_id is None or int(o.instrument_id) == instrument_id)
    ]
    fills: dict[int, list[Execution]] = {}
    if orders:
        for fill in (
            book.execute(
                select(Execution)
                .where(Execution.order_id.in_([o.id for o in orders]))
                .order_by(Execution.id)
            )
            .scalars()
            .all()
        ):
            fills.setdefault(int(fill.order_id), []).append(fill)
    acts = [
        j
        for j in journal
        if j.entry_type in _ACTS
        and j.instrument_id is not None
        and (instrument_id is None or int(j.instrument_id) == instrument_id)
    ]
    ids = sorted(
        {int(j.instrument_id) for j in acts if j.instrument_id is not None}
        | {int(o.instrument_id) for o in orders}
        | ({instrument_id} if instrument_id is not None else set())
    )
    names = tickers_on(corpus, ids, session)

    def label(iid: int) -> str:
        return names.get(iid, f"#{iid}")

    answer: list[dict[str, str]] = []
    unknown: list[str] = []
    base: dict[str, Any] = {
        "available": True,
        "caveat": CAVEAT,
        "portfolio": row.name,
        "session": str(session),
        "instrument_id": instrument_id,
        "ticker": names.get(instrument_id) if instrument_id is not None else None,
    }

    if instrument_id is None:
        if decision is not None:
            answer.append(_decision_sentence(decision))
        else:
            unknown.append(
                f"The book has no decision record for {_day(session)}, so what it considered "
                "that session is not known."
            )
        for entry in acts:
            assert entry.instrument_id is not None
            for said in _act_sentences(entry, price_exits):
                answer.append(
                    {**said, "text": f"{label(int(entry.instrument_id))}: {said['text']}"}
                )
        for order in orders:
            said = _order_sentence(order, fills.get(int(order.id), []), price_exits)
            answer.append({**said, "text": f"{label(int(order.instrument_id))}: {said['text']}"})
        return {
            **base,
            "question": f"What did the book do at the {_day(session)} close?",
            "answer": answer,
            "unknown": unknown,
        }

    observation = book.execute(
        select(RuleObservation).where(
            RuleObservation.portfolio_id == pid,
            RuleObservation.session_date == session,
            RuleObservation.instrument_id == instrument_id,
        )
    ).scalar_one_or_none()
    if draws:
        considered = any(
            j.entry_type in (str(JournalEntryKind.ENTRY), str(JournalEntryKind.DECLINED))
            for j in acts
        )
        said_of_draw, not_said = _draw_sentences(
            row, session, label(instrument_id), considered, decision
        )
        answer.extend(said_of_draw)
        unknown.extend(not_said)
    elif observation is not None:
        answer.append(_rule_sentence(observation, session))
    else:
        unknown.append(
            f"What the rule saw for {label(instrument_id)} at the {_day(session)} close is not "
            "recorded: either the book does not watch it, or the session predates the "
            "readings (first written 2026-11-28)."
        )

    held = book.execute(
        select(Position).where(
            Position.portfolio_id == pid,
            Position.instrument_id == instrument_id,
            Position.opened_on <= session,
        )
    ).scalars()
    holding = next(
        (p for p in held if p.closed_on is None or p.closed_on > session),
        None,
    )
    if holding is not None:
        answer.append(
            _say(
                f"The book held it then: "
                f"{'sold short' if holding.side == 'short' else 'bought'} on "
                f"{_day(holding.opened_on)} at "
                f"{_money(holding.average_entry_price)} a share.",
                f"position {holding.id}",
            )
        )

    for entry in acts:
        answer.extend(_act_sentences(entry, price_exits))
    for order in orders:
        answer.append(_order_sentence(order, fills.get(int(order.id), []), price_exits))
        opening = order.side in _OPENING
        reasoned = any(
            j.entry_type == (str(JournalEntryKind.ENTRY) if opening else str(JournalEntryKind.EXIT))
            for j in acts
        )
        if reasoned:
            continue
        if opening:
            unknown.append(
                "What bound the size of this buy is not recorded: it was decided before the "
                f"book began writing each order's reason ({_day(REASONS_FROM)})."
            )
        else:
            unknown.append(
                "Why it sold is not recorded: the sale was decided before the book began "
                f"writing each order's reason ({_day(REASONS_FROM)}). The record holds the sale, "
                "not which stop caused it, and this page does not guess."
            )
            sold = book.execute(
                select(Position).where(
                    Position.portfolio_id == pid,
                    Position.instrument_id == instrument_id,
                    Position.closed_on.is_not(None),
                    Position.opened_on <= session,
                )
            ).scalars()
            closed = sorted(
                (p for p in sold if p.closed_on is not None and p.closed_on >= session),
                key=lambda p: p.closed_on or session,
            )
            if closed and closed[0].stop_price is not None:
                answer.append(
                    _say(
                        f"What is recorded: the position's stop stood at "
                        f"{_money(closed[0].stop_price)} when it closed.",
                        f"position {closed[0].id}",
                    )
                )

    if holding is not None and not orders:
        answer.append(
            _say(
                "It kept it: no order to close it was sent that session. "
                + (
                    "The strategy holds a position until its stop ladder closes it."
                    if not draws
                    else "It holds each stock until its stop-loss sells it or "
                    f"{retirement.HORIZON} trading days are up."
                    if price_exits
                    else f"It has no stop-loss, and holds each stock for {retirement.HORIZON} "
                    "trading days."
                ),
                f"the orders for {_day(session)}, and the strategy's definition",
            )
        )
    if decision is not None:
        if not acts and not orders and holding is None:
            answer.append(
                _say(
                    "The book sent no order for it and refused nothing that session. Its "
                    "decision for the session is recorded, so this is a recorded nothing, "
                    "not a gap.",
                    f"the decision record for {_day(session)} (journal entry {decision.id})",
                )
            )
        answer.append(_decision_sentence(decision))
    else:
        unknown.append(
            f"The book has no decision record for {_day(session)}, so whether it considered "
            f"{label(instrument_id)} is not known."
        )

    if (
        observation is not None
        and observation.crossed_up
        and not acts
        and not orders
        and decision is not None
    ):
        # The rule signalled and nothing was done or refused: the record is
        # inconsistent with itself, and the honest answer is to say so.
        unknown.append(
            "The rule signalled, yet the book recorded neither an order nor a refusal. "
            "The record does not explain this."
        )
    verb = "do with"
    opened = [o for o in orders if o.side in _OPENING]
    closing = [o for o in orders if o.side not in _OPENING]
    if opened or closing:
        verb = {"buy": "buy", "sell": "sell", "sell_short": "short", "buy_to_cover": "cover"}.get(
            (opened or closing)[0].side, "trade"
        )
    elif any(j.entry_type == str(JournalEntryKind.DECLINED) for j in acts):
        verb = "refuse"
    question = (
        f"What did the book do with {label(instrument_id)} at the {_day(session)} close?"
        if verb == "do with"
        else f"Why did it {verb} {label(instrument_id)} at the {_day(session)} close?"
    )
    return {**base, "question": question, "answer": answer, "unknown": unknown}
