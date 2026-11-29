"""Strategies: each one, what it does, where it stands, and the evidence.

Read from ``tradeit.strategy.library`` -- the definitions the nightly run
builds from -- with three things added that are measured rather than declared:

* **The first gate, checked now.** ``tradeit.strategy.validate`` is run on the
  definition each time, and its findings are shown whether or not they pass.
  A check that only appeared when it passed would be a badge, not a check.
* **Where it runs.** The paper books that run it, read from ``--paper``: how
  many sessions recorded and the book's value, or that no book is attached.
* **The ladder from recorded promotions only.** The stage is what was
  recorded and replayed through the lifecycle's own rules; nothing here infers
  a rung from a result.

What the builder cannot do yet is stated in the payload rather than left out:
a screen that hid the missing half would read as a finished builder.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.storage.tables import Portfolio, PortfolioSnapshot
from tradeit.strategy.library import (
    LIBRARY,
    RUNG_NEEDS,
    UNSERVED_HORIZONS,
    StrategyDefinition,
)
from tradeit.strategy.lifecycle import LADDER, StrategyState
from tradeit.strategy.validate import validate

__all__ = ["NOT_BUILT", "strategies_payload"]

RUNG_LABELS: dict[StrategyState, str] = {
    StrategyState.DRAFT: "Draft",
    StrategyState.VALIDATED: "Validated",
    StrategyState.BACKTESTING: "Backtesting",
    StrategyState.OUT_OF_SAMPLE_TESTING: "Out-of-sample",
    StrategyState.PAPER_TRADING: "Paper trading",
    StrategyState.ELIGIBLE_FOR_CAPITAL: "Eligible for capital",
    StrategyState.LIVE: "Live",
    StrategyState.PAUSED: "Paused",
    StrategyState.RETIRED: "Retired",
}

#: What the Strategies area does not do yet. Kept beside the payload so the
#: screen shows the distance to the builder rather than hiding it.
NOT_BUILT = (
    "Creating or editing a strategy without code: every definition is still code.",
    "Comparing strategy versions side by side.",
    "Recording a promotion from this screen: promotions are recorded in code, with a citation.",
)


def _books(paper: Session | None, names: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in names:
        if paper is None:
            out.append({"name": name, "attached": False})
            continue
        row = paper.execute(select(Portfolio).where(Portfolio.name == name)).scalar_one_or_none()
        if row is None:
            out.append({"name": name, "attached": True, "found": False})
            continue
        count, first, last = paper.execute(
            select(
                func.count(),
                func.min(PortfolioSnapshot.session_date),
                func.max(PortfolioSnapshot.session_date),
            ).where(PortfolioSnapshot.portfolio_id == row.id)
        ).one()
        equity = (
            paper.execute(
                select(PortfolioSnapshot.equity)
                .where(PortfolioSnapshot.portfolio_id == row.id)
                .order_by(PortfolioSnapshot.session_date.desc())
                .limit(1)
            ).scalar_one_or_none()
            if count
            else None
        )
        out.append(
            {
                "name": name,
                "attached": True,
                "found": True,
                "mode": row.mode,
                "inception_date": str(row.inception_date),
                "sessions_recorded": int(count),
                "first_session": str(first) if first else None,
                "last_session": str(last) if last else None,
                "initial_capital": float(row.initial_capital),
                "equity": float(equity) if equity is not None else None,
            }
        )
    return out


def _strategy(defn: StrategyDefinition, paper: Session | None) -> dict[str, Any]:
    version = defn.version()
    report = validate(defn.engine_config(), defn.mandate)
    reached = version.has_reached
    ladder = [
        {
            "state": state.value,
            "label": RUNG_LABELS[state],
            "needs": RUNG_NEEDS[state],
            "reached": LADDER.index(state) <= LADDER.index(reached),
            "current": state is version.state,
        }
        for state in LADDER
    ]
    following = (
        LADDER[LADDER.index(version.state) + 1]
        if version.state in LADDER and version.state is not StrategyState.LIVE
        else None
    )
    return {
        "name": defn.name,
        "title": defn.title,
        "mandate": defn.mandate.value,
        "summary": defn.summary,
        "purpose": defn.purpose,
        "version": version.version,
        "digest": defn.digest,
        # What changed from the version before, and that version's digest, so
        # a changed definition is never presented as the same one.
        "revision": defn.revision or None,
        "parent_digest": defn.parent_digest,
        "parameters": [
            {"label": "Short average", "value": f"{defn.entry.fast} days"},
            {"label": "Long average", "value": f"{defn.entry.slow} days"},
            {"label": "Stop", "value": f"{defn.stop_pct * 100:g}% below entry"},
            {"label": "Engine settings", "value": defn.engine_config_name},
        ],
        "state": version.state.value,
        "state_label": RUNG_LABELS[version.state],
        "standing": defn.standing,
        "ladder": ladder,
        "next": (
            None
            if following is None
            else {
                "state": following.value,
                "label": RUNG_LABELS[following],
                "needs": RUNG_NEEDS[following],
            }
        ),
        # Findings are shown passing or failing; "passes" is the gate's own
        # answer, never this route's.
        "first_gate": {
            "passes": report.valid,
            "findings": [
                {"defect": f.defect.value, "subject": f.subject, "detail": f.detail}
                for f in report.findings
            ],
        },
        "history": [
            {
                "from": e.frm.value,
                "to": e.to.value,
                "citation": e.citation,
                "recorded_at": e.recorded_at.isoformat(),
            }
            for e in version.history
        ],
        "findings": [
            {
                "source": f.source,
                "recorded": str(f.recorded),
                "text": f.text,
                "caveat": f.caveat,
            }
            for f in defn.findings
        ],
        "runs_in": _books(paper, defn.runs_in),
    }


def strategies_payload(paper: Session | None = None) -> dict[str, Any]:
    """Every strategy in the library, and the horizons none serves."""
    return {
        "available": True,
        "strategies": [_strategy(defn, paper) for defn in LIBRARY],
        "unserved": {mandate.value: why for mandate, why in UNSERVED_HORIZONS.items()},
        "not_built": list(NOT_BUILT),
    }
