"""What changed at a close: the paper book's own record, set against the close before.

**The question a portfolio manager asks first each morning**, and one the
screens could not answer: Today showed the book *as it stands*, Ask explained
*one act* at a time, and neither said what was different from yesterday. This
reads two recorded closes and lists the differences -- nothing else.

Every item names the rows it was read from, as Ask's sentences do, and what
the record cannot say is returned under ``unknown``, never filled in:

* **value** -- equity at the two ``portfolio_snapshots``, beside the same
  change for holding every stock the book could pick (`paper_route._benchmark`),
  because a day's gain shown alone invites the conclusion ADR-0040 ruled out;
* **filled** -- the ``executions`` dated that session, each with its order and,
  for a sale, the reason journalled when it was decided;
* **decided** -- the ``orders`` stamped at that close, to be worked at the next
  open, with whether they have filled since;
* **refused** -- that session's ``declined`` journal rows;
* **rule** -- the stocks whose ``rule_observations`` reading *changed* between
  the two closes: a new signal, a fall back below (which re-arms the rule), a
  stock newly left out or considered again, one that stopped or started being
  watched. A stock that read the same at both closes is not a change and is
  not listed.

* **stops** -- each holding whose stop moved at that close, read from its
  ``stop_observations`` row: from where, to where, and on which rung, with the
  high (or a short's low) and the ATR the ladder read. A stop that did not
  move is not a change and is not listed.

**What it does not report, and says so.** Until 2026-12-06 the book kept each
position's current stop and not its history, so for a close before its first
``stop_observations`` row a stop that moved that night cannot be told from one
that moved a week earlier, and the payload says so. Inferring the move from the
trailing-stop formula would be a second implementation of the ladder, which is
exactly what the split-fix addendum of ``PRODUCT_GAP_2026-11-28.md`` found going
stale in thirteen scripts -- which is why the stops are recorded instead.

**Rejected: diffing the Today payload of two dates.** Today is built for the
current close (marks, freshness, the latest risk snapshot) and recomputing it
for a past date would return today's marks under yesterday's heading. The
differences are read from the dated rows directly instead.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.api.ask_route import EXIT_WORDS, STAGE_WORDS
from tradeit.api.paper_route import _benchmark, draws_at_random, sells_on_price, tickers_on
from tradeit.execution.journal import JournalEntryKind
from tradeit.storage.tables import (
    Execution,
    JournalEntry,
    Order,
    Portfolio,
    PortfolioSnapshot,
    RuleObservation,
    StopObservation,
)
from tradeit.strategy.library import SWING_BASELINE

__all__ = ["GROUPS", "STOPS_NOT_RECORDED", "session_changes"]

#: The groups, in the order a reader wants them. Titles are the screen's.
GROUPS = {
    "value": "Value",
    "filled": "Traded",
    "decided": "Decided for the next open",
    "stops": "Stops moved",
    "refused": "Refused",
    "rule": "The rule read differently",
}

STOPS_NOT_RECORDED = (
    "When each stop moved is not recorded for this close: the book kept each holding's "
    "current stop but not its history until 6 Dec 2026, so a stop raised at this close "
    "cannot be told from one raised earlier. Today shows where each stop stands now."
)


def _stop_moved(row: StopObservation) -> str:
    """One stop's move, in words, from its own recorded row."""
    long = row.side == "long"
    verb = "raised" if long else "lowered"
    head = f"stop {verb} from {_money(row.stop_before)} to {_money(row.stop_after)}"
    if row.rung == "trailing" and row.extreme is not None:
        gap = abs(Decimal(str(row.extreme)) - Decimal(str(row.stop_after)))
        where = "below its high" if long else "above its low"
        tail = f", trailing {_money(gap)} {where} of {_money(row.extreme)} since entry" + (
            f" (average daily range {_money(row.atr)})" if row.atr is not None else ""
        )
    elif row.rung == "breakeven":
        tail = ", the price it was " + ("bought" if long else "sold short") + " at"
    else:
        tail = ""
    return f"{head}{tail}, at {row.r_multiple:.2f}R."


#: Order sides in words. A long is bought and sold; a short is sold short and
#: covered (SHORT_SIDE_DESIGN.md §5).
_DID = {"buy": "bought", "sell": "sold", "sell_short": "sold short", "buy_to_cover": "covered"}
_WILL = {"buy": "buy", "sell": "sell", "sell_short": "sell short", "buy_to_cover": "buy back"}

FAST = SWING_BASELINE.entry.fast
SLOW = SWING_BASELINE.entry.slow


def _day(value: dt.date) -> str:
    return f"{value:%a} {value.day} {value:%b}"


def _money(value: Any) -> str:
    return f"${Decimal(str(value)):,.2f}"


def _shares(value: Any) -> str:
    """The count with its unit: ``15 shares``, ``1 share``."""
    number = Decimal(str(value))
    count = f"{number:,.0f}" if number == number.to_integral_value() else f"{number:,}"
    return f"{count} share{'' if number == 1 else 's'}"


def _signed_pct(value: float) -> str:
    return f"{'+' if value > 0 else ''}{value:.2%}"


def _item(group: str, text: str, source: str, instrument_id: int | None = None) -> dict[str, Any]:
    return {"group": group, "text": text, "source": source, "instrument_id": instrument_id}


def _decided_on(order: Order) -> dt.date | None:
    """The session an order was decided at: it is stamped at that close."""
    return order.submitted_at.date() if order.submitted_at is not None else None


def _rule_changes(
    before: dict[int, RuleObservation], after: dict[int, RuleObservation], since: dt.date
) -> list[tuple[int, str]]:
    """``(instrument, sentence)`` for each stock whose reading changed."""
    out: list[tuple[int, str]] = []
    for iid in sorted(set(before) | set(after)):
        old, new = before.get(iid), after.get(iid)
        if new is None:
            out.append((iid, f"no longer watched: the rule read it at the {_day(since)} close"))
            continue
        if old is None:
            out.append((iid, "watched from this close"))
            continue
        if new.excluded is not None and old.excluded is None:
            out.append((iid, f"left out at this close: {new.excluded}"))
            continue
        if new.excluded is None and old.excluded is not None:
            out.append((iid, f"considered again (left out at the {_day(since)} close)"))
            continue
        if new.excluded is not None:
            continue  # left out at both: not a change
        if old.printed and not new.printed:
            out.append((iid, "did not trade at this close, so the rule had no new price"))
            continue
        if new.crossed_up:
            out.append(
                (
                    iid,
                    f"signalled: its {FAST}-day average crossed above its {SLOW}-day average",
                )
            )
            continue
        if old.above is True and new.above is False:
            out.append(
                (
                    iid,
                    f"fell back below: its {FAST}-day average dropped under its {SLOW}-day "
                    "average, so the rule can signal on it again",
                )
            )
            continue
        if old.sessions_held < SLOW <= new.sessions_held:
            out.append((iid, f"reached the {SLOW} sessions of prices the rule needs to read it"))
    return out


def session_changes(
    book: Session,
    row: Portfolio,
    *,
    session: dt.date | None = None,
    corpus: Session | None = None,
    forward: Session | None = None,
    benchmark: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What differed at ``session`` (default: the book's last close) from the close before.

    ``benchmark`` is the Today payload's, when the caller already computed it;
    otherwise it is computed from ``forward`` if one is attached.
    """
    pid = int(row.id)
    # A book that draws at random reads no stock between draws, so it has no
    # readings to compare and none missing; saying "not recorded" every night
    # would report a gap where there is nothing to record.
    draws = draws_at_random(str(row.name))
    # One that never sells on price still records where a stop would stand.
    # Those moves protect nothing, so they are not listed as stops.
    price_exits = sells_on_price(str(row.name))
    snapshots = (
        book.execute(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == pid)
            .order_by(PortfolioSnapshot.session_date)
        )
        .scalars()
        .all()
    )
    if not snapshots:
        return {"available": False, "note": "no close recorded yet, so nothing has changed"}
    days = [s.session_date for s in snapshots]
    day = session if session is not None else days[-1]
    if day not in days:
        return {"available": False, "note": f"the book recorded no close on {day}"}
    at = days.index(day)
    if at == 0:
        return {
            "available": False,
            "session": str(day),
            "note": f"{_day(day)} is the book's first recorded close: there is no close before it "
            "to compare with",
        }
    previous = days[at - 1]
    now, then = snapshots[at], snapshots[at - 1]

    journal = (
        book.execute(
            select(JournalEntry)
            .where(JournalEntry.portfolio_id == pid, JournalEntry.session_date == day)
            .order_by(JournalEntry.id)
        )
        .scalars()
        .all()
    )
    decision = next((j for j in journal if j.entry_type == str(JournalEntryKind.DECISION)), None)
    refusals = [
        j
        for j in journal
        if j.entry_type == str(JournalEntryKind.DECLINED) and j.instrument_id is not None
    ]
    orders = book.execute(select(Order).where(Order.portfolio_id == pid)).scalars().all()
    by_id = {int(o.id): o for o in orders}
    decided = [o for o in orders if _decided_on(o) == day]
    fills = (
        book.execute(
            select(Execution)
            .where(Execution.portfolio_id == pid, Execution.session_date == day)
            .order_by(Execution.id)
        )
        .scalars()
        .all()
    )
    filled_later: dict[int, dt.date] = {}
    if decided:
        for fill in book.execute(
            select(Execution).where(Execution.order_id.in_([o.id for o in decided]))
        ).scalars():
            filled_later.setdefault(int(fill.order_id), fill.session_date)
    # The reason a sale was decided is journalled at the close that decided
    # it, which is the session before the one it filled in.
    sale_reasons: dict[tuple[dt.date, int], str] = {}
    sold_orders = [by_id[int(f.order_id)] for f in fills if int(f.order_id) in by_id]
    reason_days = sorted({d for d in (_decided_on(o) for o in sold_orders) if d is not None})
    if reason_days:
        for entry in book.execute(
            select(JournalEntry).where(
                JournalEntry.portfolio_id == pid,
                JournalEntry.entry_type == str(JournalEntryKind.EXIT),
                JournalEntry.session_date.in_(reason_days),
            )
        ).scalars():
            if entry.instrument_id is not None:
                reason = str((entry.context or {}).get("reason", ""))
                sale_reasons[(entry.session_date, int(entry.instrument_id))] = EXIT_WORDS.get(
                    reason, reason.replace("_", " ")
                )

    observed = sorted(
        {
            d
            for d in book.execute(
                select(RuleObservation.session_date)
                .where(
                    RuleObservation.portfolio_id == pid,
                    RuleObservation.session_date <= day,
                )
                .distinct()
            ).scalars()
        }
    )

    def readings(on: dt.date) -> dict[int, RuleObservation]:
        return {
            int(o.instrument_id): o
            for o in book.execute(
                select(RuleObservation).where(
                    RuleObservation.portfolio_id == pid, RuleObservation.session_date == on
                )
            ).scalars()
        }

    rule: list[tuple[int, str]] = []
    rule_since: dt.date | None = None
    unknown: list[str] = []
    if draws:
        pass
    elif observed and observed[-1] == day and len(observed) > 1:
        rule_since = observed[-2]
        rule = _rule_changes(readings(rule_since), readings(day), rule_since)
    elif observed and observed[-1] == day:
        unknown.append(
            f"How the rule read each stock before {_day(day)} is not recorded: this is the first "
            "close with readings, so nothing can be compared."
        )
    else:
        unknown.append(
            f"The rule's readings for {_day(day)} are not recorded (first written 2026-11-28), so "
            "which stocks it read differently is not known."
        )

    first_stops = book.execute(
        select(func.min(StopObservation.session_date)).where(StopObservation.portfolio_id == pid)
    ).scalar_one()
    stops_recorded = first_stops is not None and first_stops <= day and decision is not None
    moved = (
        [
            row
            for row in book.execute(
                select(StopObservation)
                .where(StopObservation.portfolio_id == pid, StopObservation.session_date == day)
                .order_by(StopObservation.instrument_id)
            ).scalars()
            if row.stop_after != row.stop_before
        ]
        if stops_recorded and price_exits
        else []
    )

    ids = sorted(
        {int(r.instrument_id) for r in moved}
        | {int(f.instrument_id) for f in fills}
        | {int(o.instrument_id) for o in decided}
        | {int(j.instrument_id) for j in refusals if j.instrument_id is not None}
        | {iid for iid, _ in rule}
    )
    names = tickers_on(corpus, ids, day)

    def label(iid: int) -> str:
        return names.get(iid, f"#{iid}")

    items: list[dict[str, Any]] = []

    # ---- value
    snap_source = f"the portfolio snapshots for {previous} and {day}"
    if then.equity and then.equity > 0:
        change = now.equity - then.equity
        pct = float(now.equity / then.equity - 1)
        text = (
            f"Equity {'rose' if change > 0 else 'fell' if change < 0 else 'was unchanged'}"
            + (f" {_money(abs(change))} ({_signed_pct(pct)})" if change != 0 else "")
            + f" since the {_day(previous)} close, to {_money(now.equity)}."
        )
        if benchmark is None and forward is not None:
            benchmark = _benchmark(forward, days[0], days[: at + 1])
        levels = {
            h["session"]: h["level"]
            for h in ((benchmark or {}).get("history") or [])
            if isinstance(h, dict)
        }
        if (benchmark or {}).get("available") and str(previous) in levels and str(day) in levels:
            held = levels[str(day)] / levels[str(previous)] - 1
            text += (
                f" Holding every stock it could pick, in equal amounts, moved "
                f"{_signed_pct(held)} over the same close."
            )
            snap_source += ", and the forward record's closes for the comparison"
        else:
            unknown.append(
                "How holding every stock moved over the same close is not computed: "
                + str((benchmark or {}).get("note") or "no forward record is attached")
                + "."
            )
        items.append(_item("value", text, snap_source))
    if now.position_count != then.position_count:
        items.append(
            _item(
                "value",
                f"It holds {now.position_count} position"
                f"{'' if now.position_count == 1 else 's'}, from {then.position_count}.",
                snap_source.split(", and")[0],
            )
        )

    # ---- filled
    for fill in fills:
        order = by_id.get(int(fill.order_id))
        side = order.side if order is not None else str(fill.side)
        decided_at = _decided_on(order) if order is not None else None
        text = (
            f"{label(int(fill.instrument_id))}: {_DID.get(side, side)} "
            f"{_shares(fill.quantity)} at {_money(fill.price)}"
            + (f", decided at the {_day(decided_at)} close" if decided_at else "")
        )
        why = sale_reasons.get((decided_at, int(fill.instrument_id))) if decided_at else None
        if side in ("sell", "buy_to_cover"):
            text += f", because {why}." if why else ". Why is not journalled."
        else:
            text += "."
        items.append(
            _item(
                "filled",
                text,
                f"fill {fill.id}" + (f", order {order.id}" if order is not None else ""),
                int(fill.instrument_id),
            )
            # The same facts unworded, for the nightly
            # notification (`tradeit.api.nightly_text`), which has no room for the sentence.
            | {
                "trade": {
                    "reference": label(int(fill.instrument_id)),
                    "side": side,
                    "price": float(fill.price),
                    "why": why,
                }
            }
        )

    # ---- decided
    for order in sorted(decided, key=lambda o: label(int(o.instrument_id))):
        when = filled_later.get(int(order.id))
        # Read back on a later morning, the order may have filled since: it
        # then reads as decided, not as still to come.
        verb = _WILL.get(order.side, order.side)
        head = f"decided to {verb}" if when else f"will {verb}"
        tail = f"; filled {_day(when)}" if when else f"; not filled yet (status: {order.status})"
        items.append(
            _item(
                "decided",
                f"{label(int(order.instrument_id))}: {head} "
                f"{_shares(order.quantity)} at the next open"
                + (
                    f", stop {_money(order.intended_stop_price)}"
                    if price_exits
                    and order.intended_stop_price is not None
                    and order.side in ("buy", "sell_short")
                    else ""
                )
                + tail
                + ".",
                f"order {order.id}",
                int(order.instrument_id),
            )
        )

    # ---- stops
    for stop in sorted(moved, key=lambda r: label(int(r.instrument_id))):
        items.append(
            _item(
                "stops",
                f"{label(int(stop.instrument_id))}: {_stop_moved(stop)}",
                f"stop observation {stop.id}",
                int(stop.instrument_id),
            )
        )

    # ---- refused
    for entry in refusals:
        assert entry.instrument_id is not None
        context = entry.context or {}
        reasons = context.get("reasons")
        named = ", ".join(str(r) for r in reasons) if isinstance(reasons, list) and reasons else ""
        items.append(
            _item(
                "refused",
                f"{label(int(entry.instrument_id))}: refused by "
                + STAGE_WORDS.get(str(context.get("stage")), "an unrecorded stage")
                + (f" (rule: {named})" if named else "")
                + ".",
                f"journal entry {entry.id}",
                int(entry.instrument_id),
            )
        )
    if decision is None:
        unknown.append(
            f"The book has no decision record for {_day(day)}, so a close with no trade and no "
            "refusal cannot be told from one whose decisions were not written."
        )

    # ---- rule
    for iid, said in sorted(rule, key=lambda r: label(r[0])):
        items.append(
            _item(
                "rule",
                f"{label(iid)}: {said}.",
                f"the rule's readings at the {rule_since} and {day} closes",
                iid,
            )
        )

    if price_exits and not stops_recorded and (now.position_count or then.position_count):
        unknown.append(STOPS_NOT_RECORDED)
    return {
        "available": True,
        "session": str(day),
        "previous_session": str(previous),
        "rule_since": str(rule_since) if rule_since is not None else None,
        "decision_recorded": decision is not None,
        "groups": [
            {"key": key, "title": title, "items": [i for i in items if i["group"] == key]}
            for key, title in GROUPS.items()
        ],
        "tickers": {str(i): names[i] for i in ids if i in names},
        "unknown": unknown,
        "sessions": [str(d) for d in days],
    }
