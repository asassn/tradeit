"""Opportunities: what each horizon would consider at the last close, and why.

**Read from what the nightly run recorded, never recomputed.** The rows are
``rule_observations`` -- what the swing rule held for every security it watches
-- joined to what the book did at the same close: the buys it placed, the
candidates it refused and why, and what it already holds. See
``tradeit.opportunity.screen`` for why a recorded reading beats a fresh scan.

**No verdict, and no score across horizons** (ADR-0035, ADR-0036). The order
within each group is the rule's own measure -- how far the short average sits
from the long one -- which is the number the rule ranks its candidates by, not
a rating of the stock. Volatility is shown as evidence with its record
attached, in both directions, because it is the one measured signal that
survives (``docs/SIGNAL_SCOREBOARD.md``): quieter stocks earned more out of
sample (§35), and as a portfolio that was not profitable (§37).

Day and Retirement are present with their reasons rather than missing, the
same as on the stock page: a horizon absent from the screen could not be told
from one nobody thought of.

**History is the recorded readings, and only those** (added 2026-12-04). Any
close the nightly run recorded can be viewed as it stood -- what the book held
is read as of that close, not today -- and each row carries its last
:data:`TRAIL` recorded readings and the last earlier close at which it
signalled. The rejected alternative was to compute the rule over the corpus's
price history, which would give years of trail at once: that is the second
implementation of the rule ``tradeit.opportunity.screen`` declined to build,
and a trail that mixed recomputed closes with recorded ones could not say
which of them the deciding rule actually held. So the trail starts where the
record does, says so, and grows a close a night.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.api.freshness import due_sessions_after
from tradeit.api.paper_route import tickers_on
from tradeit.core.enums import PositionStatus
from tradeit.execution.journal import JournalEntryKind
from tradeit.storage.tables import (
    JournalEntry,
    Order,
    Portfolio,
    Position,
    RuleObservation,
)
from tradeit.strategy.library import SWING_BASELINE, UNSERVED_HORIZONS

__all__ = ["HORIZONS", "SWING_RULE", "TRAIL", "opportunities_payload", "stock_reading"]

#: The rule the swing book runs, from its one definition
#: (``tradeit.strategy.library``), which the nightly run also builds from. Until
#: 2026-11-28 these were literals here, pinned to the run's own literals by a
#: regex; now neither restates the other.
FAST_SESSIONS = SWING_BASELINE.entry.fast
SLOW_SESSIONS = SWING_BASELINE.entry.slow
STOP_PCT = float(SWING_BASELINE.stop_pct)
SWING_RULE: dict[str, Any] = {
    "fast": FAST_SESSIONS,
    "slow": SLOW_SESSIONS,
    "stop_pct": STOP_PCT,
    "text": SWING_BASELINE.summary,
}

#: Why the other two horizons have nothing to consider.
HORIZONS = {mandate.value: why for mandate, why in UNSERVED_HORIZONS.items()}

#: How many recorded closes each row's trail reaches back, the current one
#: included: two trading weeks, enough to see a stock approach or leave the
#: line without making every row a chart.
TRAIL = 10

# No trial count here: it said 145 while the ledger read 146. The count
# belongs to the trial ledger and rots anywhere else.
CAVEAT = (
    "No strategy here has a proven edge: no research trial found one that beat "
    "simply holding the stocks (ADR-0040). This shows what the rule would do, not "
    "what is worth doing."
)


def _f(value: Any) -> float | None:
    return None if value is None else float(value)


def _group(o: RuleObservation) -> str:
    if o.excluded is not None or o.sessions_held < SLOW_SESSIONS:
        return "not_considered"
    if o.crossed_up:
        return "signalled"
    return "above" if o.above else "below"


def _gap(o: RuleObservation) -> float | None:
    if o.fast_mean is None or o.slow_mean is None or o.slow_mean <= 0:
        return None
    return float(o.fast_mean / o.slow_mean - 1)


def _book(
    book: Session, corpus: Session | None, row: Portfolio, session: dt.date | None = None
) -> dict[str, Any]:
    pid = int(row.id)
    base: dict[str, Any] = {"name": row.name, "mode": row.mode}
    recorded = list(
        book.execute(
            select(RuleObservation.session_date)
            .where(RuleObservation.portfolio_id == pid)
            .distinct()
            .order_by(RuleObservation.session_date.desc())
        ).scalars()
    )
    if session is not None and recorded and session not in recorded:
        # A day asked for and not recorded is said to be missing, never
        # answered with the nearest close that was.
        return {
            **base,
            "observed": False,
            "sessions": [str(d) for d in recorded],
            "note": (
                f"no reading is recorded for {session}. The recorded closes run from "
                f"{recorded[-1]} to {recorded[0]}"
            ),
        }
    day = session if session is not None else (recorded[0] if recorded else None)
    if day is None:
        # Not "nothing to consider": a book recorded before the table existed,
        # or one with no session yet, has no reading at all.
        return {
            **base,
            "observed": False,
            "note": (
                "the nightly run has not recorded what the rule saw for this book yet. "
                "It does from its next session onward"
            ),
        }

    observations = (
        book.execute(
            select(RuleObservation).where(
                RuleObservation.portfolio_id == pid, RuleObservation.session_date == day
            )
        )
        .scalars()
        .all()
    )
    # Held at that close: opened by it, and not closed by it. A position
    # closed on a session was sold at that session's open, so it was not held
    # at its close. At the latest close this is the open book, measured both
    # ways in the tests.
    held = {
        int(p.instrument_id): p
        for p in book.execute(
            select(Position).where(
                Position.portfolio_id == pid,
                Position.opened_on <= day,
                (Position.closed_on.is_(None) & (Position.status == str(PositionStatus.OPEN)))
                | (Position.closed_on > day),
            )
        )
        .scalars()
        .all()
    }
    bought = {
        int(o.instrument_id)
        for o in book.execute(select(Order).where(Order.portfolio_id == pid)).scalars().all()
        if o.side == "buy" and o.submitted_at is not None and o.submitted_at.date() == day
    }
    refused: dict[int, dict[str, Any]] = {}
    for entry in (
        book.execute(
            select(JournalEntry).where(
                JournalEntry.portfolio_id == pid,
                JournalEntry.session_date == day,
                JournalEntry.entry_type == str(JournalEntryKind.DECLINED),
            )
        )
        .scalars()
        .all()
    ):
        if entry.instrument_id is None:
            continue
        context = entry.context or {}
        reasons = context.get("reasons")
        refused[int(entry.instrument_id)] = {
            "stage": context.get("stage"),
            "reasons": [str(r) for r in reasons] if isinstance(reasons, list) else [],
        }

    ids = sorted(int(o.instrument_id) for o in observations)
    names = tickers_on(corpus, ids, day)
    # Ranked among the securities with a reading at this close. "Quieter than"
    # is the share of the others that were more volatile -- a position in this
    # universe on this day, not a threshold.
    vols = sorted(o.volatility_60 for o in observations if o.volatility_60 is not None)

    def quieter_than(vol: float | None) -> float | None:
        if vol is None or len(vols) < 2:
            return None
        louder = sum(1 for v in vols if v > vol)
        return louder / (len(vols) - 1)

    # The trail: this close and up to TRAIL - 1 recorded before it, oldest
    # first, so a row can say whether it is nearing the line or leaving it.
    window = [d for d in recorded if d <= day][:TRAIL]
    trails: dict[int, list[dict[str, Any]]] = {}
    for o in (
        book.execute(
            select(RuleObservation)
            .where(
                RuleObservation.portfolio_id == pid,
                RuleObservation.session_date.in_(window),
            )
            .order_by(RuleObservation.session_date)
        )
        .scalars()
        .all()
    ):
        trails.setdefault(int(o.instrument_id), []).append(
            {"session": str(o.session_date), "group": _group(o), "gap": _gap(o)}
        )
    # The last earlier close at which each stock signalled, from the whole
    # record before this close and not only the trail.
    signalled_before = {
        int(iid): str(last)
        for iid, last in book.execute(
            select(RuleObservation.instrument_id, func.max(RuleObservation.session_date))
            .where(
                RuleObservation.portfolio_id == pid,
                RuleObservation.session_date < day,
                RuleObservation.crossed_up.is_(True),
            )
            .group_by(RuleObservation.instrument_id)
        ).all()
    }

    rows = []
    for o in observations:
        iid = int(o.instrument_id)
        gap = _gap(o)
        group = _group(o)
        position = held.get(iid)
        if iid in bought:
            action: dict[str, Any] | None = {"kind": "bought"}
        elif iid in refused:
            action = {"kind": "refused", **refused[iid]}
        elif position is not None:
            action = {"kind": "held", "since": str(position.opened_on)}
        else:
            action = None
        rows.append(
            {
                "instrument_id": iid,
                "ticker": names.get(iid),
                "group": group,
                "close": _f(o.close),
                "printed": o.printed,
                "gap": gap,
                "sessions_held": o.sessions_held,
                "volatility_60": o.volatility_60,
                "quieter_than": quieter_than(o.volatility_60),
                "excluded": o.excluded,
                "book": action,
                "trail": trails.get(iid, []),
                "signalled_before": signalled_before.get(iid),
            }
        )

    # The rule's own order: candidates by how far the short average has
    # cleared the long one (its ranking score); the rest by how near each is
    # to the line it would have to cross.
    def order(row: dict[str, Any]) -> tuple[int, float, str]:
        group_rank = ["signalled", "below", "above", "not_considered"].index(row["group"])
        gap = row["gap"]
        if gap is None:
            key = 0.0
        elif row["group"] == "signalled":
            key = -gap
        else:
            key = abs(gap)
        return (group_rank, key, row["ticker"] or "")

    rows.sort(key=order)
    behind, _ = due_sessions_after(day)
    return {
        **base,
        "observed": True,
        "session": str(day),
        "latest": day == recorded[0],
        "sessions": [str(d) for d in recorded],
        # Where the record begins: a trail that reaches it is as long as the
        # record, not as long as the stock's history.
        "record_from": str(recorded[-1]),
        "sessions_behind": behind,
        "watched": len(rows),
        "rows": rows,
    }


def opportunities_payload(
    book: Session, *, corpus: Session | None = None, session: dt.date | None = None
) -> dict[str, Any]:
    """Every portfolio in the book, with what its rule saw at a recorded close.

    ``session`` picks the close; without one, each book's latest.
    """
    portfolios = book.execute(select(Portfolio).order_by(Portfolio.id)).scalars().all()
    return {
        "available": True,
        "rule": SWING_RULE,
        "caveat": CAVEAT,
        "horizons": HORIZONS,
        "portfolios": [_book(book, corpus, row, session) for row in portfolios],
    }


def stock_reading(
    book: Session, *, instrument_id: int, corpus: Session | None = None
) -> dict[str, Any]:
    """What each horizon says about one stock, for its page (2026-12-04).

    **Opportunities' own reading, filtered to one row**, not a second
    computation: the stock page and the screener cannot disagree about where a
    stock stands, its trail or what the book did with it, because they are the
    same row. Computing every row to keep one costs about 30 ms on the real
    book (measured with the endpoint on 2026-12-04).

    A stock the swing rule does not watch gets ``row: None`` beside the size
    of the universe it does watch -- "not watched" is a fact about the book's
    universe, and must not read as "below the line" or as a blank.
    """
    payload = opportunities_payload(book, corpus=corpus)
    out: list[dict[str, Any]] = []
    for p in payload["portfolios"]:
        if not p["observed"]:
            out.append({"name": p["name"], "observed": False, "note": p["note"]})
            continue
        row = next((r for r in p["rows"] if r["instrument_id"] == instrument_id), None)
        out.append(
            {
                "name": p["name"],
                "observed": True,
                "session": p["session"],
                "sessions_behind": p["sessions_behind"],
                "record_from": p["record_from"],
                "watched": p["watched"],
                "row": row,
            }
        )
    return {
        "rule": payload["rule"],
        "caveat": payload["caveat"],
        "horizons": payload["horizons"],
        "portfolios": out,
    }
