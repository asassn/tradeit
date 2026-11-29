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
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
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

__all__ = ["HORIZONS", "SWING_RULE", "opportunities_payload"]

#: The rule the swing book runs, as the nightly run constructs it in
#: ``scripts/paper_live_shape.py``. The record does not store the rule's
#: windows, so they are stated here and ``tests/unit/test_api_opportunities.py``
#: pins this text to that construction: if the run changes, the test fails
#: rather than the screen describing a rule nobody runs.
FAST_SESSIONS = 50
SLOW_SESSIONS = 200
STOP_PCT = 0.08
SWING_RULE: dict[str, Any] = {
    "fast": FAST_SESSIONS,
    "slow": SLOW_SESSIONS,
    "stop_pct": STOP_PCT,
    "text": (
        "Buys when a stock's 50-day average price crosses above its 200-day average, "
        "with a stop 8% below the entry."
    ),
}

#: Why the other two horizons have nothing to consider. Statements about the
#: system, not about any stock; update them when that changes.
HORIZONS = {
    "day": "Not running: it needs intraday prices the system does not have (ADR-0030).",
    "retirement": "Not running: no strategy has been defined for it.",
}

CAVEAT = (
    "No strategy here has a proven edge: 145 research trials found none that beat "
    "simply holding the stocks (ADR-0040). This shows what the rule would do, not "
    "what is worth doing."
)


def _f(value: Any) -> float | None:
    return None if value is None else float(value)


def _book(book: Session, corpus: Session | None, row: Portfolio) -> dict[str, Any]:
    pid = int(row.id)
    base: dict[str, Any] = {"name": row.name, "mode": row.mode}
    day = book.execute(
        select(RuleObservation.session_date)
        .where(RuleObservation.portfolio_id == pid)
        .order_by(RuleObservation.session_date.desc())
        .limit(1)
    ).scalar_one_or_none()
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
    held = {
        int(p.instrument_id): p
        for p in book.execute(
            select(Position).where(
                Position.portfolio_id == pid, Position.status == str(PositionStatus.OPEN)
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

    rows = []
    for o in observations:
        iid = int(o.instrument_id)
        gap = (
            float(o.fast_mean / o.slow_mean - 1)
            if o.fast_mean is not None and o.slow_mean is not None and o.slow_mean > 0
            else None
        )
        if o.excluded is not None or o.sessions_held < SLOW_SESSIONS:
            group = "not_considered"
        elif o.crossed_up:
            group = "signalled"
        elif o.above:
            group = "above"
        else:
            group = "below"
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
        "sessions_behind": behind,
        "watched": len(rows),
        "rows": rows,
    }


def opportunities_payload(book: Session, *, corpus: Session | None = None) -> dict[str, Any]:
    """Every portfolio in the book, with what its rule saw at its last close."""
    portfolios = book.execute(select(Portfolio).order_by(Portfolio.id)).scalars().all()
    return {
        "available": True,
        "rule": SWING_RULE,
        "caveat": CAVEAT,
        "horizons": HORIZONS,
        "portfolios": [_book(book, corpus, row) for row in portfolios],
    }
