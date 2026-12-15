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

**The builder's first slice** (2026-12-04, ``STRATEGY_BUILDER.md`` §11, ADR-0041):
every version in the definition store (``tradeit.strategy.store``) is listed
under its strategy; a draft can be checked and saved as a new version; two
versions can be compared field by field; and every strategy shows what
testing a version would cost against the trial ledger file. **Nothing here can
run a result**, so nothing here can spend a trial: testing from the screen is
the second slice, and is listed as not built.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.api.paper_route import book_identity
from tradeit.backtesting.ledger_file import trial_cost
from tradeit.storage.tables import Portfolio, PortfolioSnapshot
from tradeit.strategy import retirement
from tradeit.strategy.library import (
    LIBRARY,
    RUNG_NEEDS,
    UNSERVED_HORIZONS,
    CrossoverEntry,
    StrategyDefinition,
)
from tradeit.strategy.lifecycle import LADDER, StrategyState
from tradeit.strategy.store import (
    DraftInput,
    StoredVersion,
    check_inputs,
    load_store,
    percent,
    save_draft,
    summary_of,
)
from tradeit.strategy.validate import validate

__all__ = [
    "NOT_BUILT",
    "NOT_COMPOSABLE",
    "check_draft",
    "compare_versions",
    "save_version",
    "strategies_payload",
]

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
    "Testing a version from this screen: designed (ADR-0041), not built. Every test "
    "is a trial, registered before it runs.",
    "Changing the engine settings (risk, sizing, the stop ladder) from the editor. "
    "They are portfolio controls, kept out of a strategy's reach.",
    "Recording a promotion from this screen: promotions are recorded in code, with a citation.",
)

#: What the registries hold that no definition can run yet (ADR-0041
#: decision 6). Listed so the editor shows the distance, not a smaller world.
NOT_COMPOSABLE = (
    "Chart patterns (flags, bases, cups): detected, but the backtester cannot run "
    "them from a definition yet.",
    "Indicators other than the two moving averages.",
    "Ranking stocks by a measured signal, such as volatility.",
    "Fundamental filters on point-in-time company data.",
    "Going short with this rule: the short side is built, but the crossover rule only enters long.",
)


def _books(papers: Sequence[Session], names: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in names:
        identity = book_identity(name)
        known = {"name": name, "title": identity.title if identity else None}
        if not papers:
            out.append({**known, "attached": False})
            continue
        found = next(
            (
                (paper, row)
                for paper in papers
                for row in paper.execute(select(Portfolio).where(Portfolio.name == name)).scalars()
            ),
            None,
        )
        if found is None:
            out.append({**known, "attached": True, "found": False})
            continue
        paper, row = found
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
                **known,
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


def _rungs(current: StrategyState, reached: StrategyState) -> list[dict[str, Any]]:
    return [
        {
            "state": state.value,
            "label": RUNG_LABELS[state],
            "needs": RUNG_NEEDS[state],
            "reached": LADDER.index(state) <= LADDER.index(reached),
            "current": state is current,
        }
        for state in LADDER
    ]


def _retirement(papers: Sequence[Session]) -> dict[str, Any]:
    """The Retirement strategy's card, in the shape of every other.

    Its rule is a draw rather than a crossover, so it is not a builder
    definition: it has no stored versions and cannot be drafted from here,
    and ``in_builder`` says so instead of showing an empty list of versions.
    """
    defn = retirement.STRATEGY
    report = validate(defn.engine_config(), defn.mandate)
    return {
        "name": defn.name,
        "title": defn.title,
        "mandate": defn.mandate.value,
        "summary": defn.summary,
        "purpose": defn.purpose,
        "version": 1,
        "digest": defn.digest,
        "revision": None,
        "parent_digest": None,
        "in_builder": False,
        "parameters": [
            {"label": "Picks stocks every", "value": f"{retirement.HORIZON} trading days"},
            {"label": "Share picked", "value": f"{retirement.FRACTION:.0%} of those that qualify"},
            {
                "label": "To qualify",
                "value": (
                    f"{retirement.MIN_HISTORY} days of prices, and "
                    f"${retirement.MIN_DOLLAR_VOLUME:,} a day traded"
                ),
            },
            {"label": "Stop", "value": f"{percent(retirement.STOP_PCT)}% below entry, then rising"},
            {"label": "Longest held", "value": f"{retirement.HORIZON} trading days"},
        ],
        "state": StrategyState.DRAFT.value,
        "state_label": RUNG_LABELS[StrategyState.DRAFT],
        "standing": defn.standing,
        "ladder": _rungs(StrategyState.DRAFT, StrategyState.DRAFT),
        "next": {
            "state": StrategyState.VALIDATED.value,
            "label": RUNG_LABELS[StrategyState.VALIDATED],
            "needs": RUNG_NEEDS[StrategyState.VALIDATED],
        },
        "first_gate": {
            "passes": report.valid,
            "note": None if report.valid else defn.gate_note,
            "findings": [
                {"defect": f.defect.value, "subject": f.subject, "detail": f.detail}
                for f in report.findings
            ],
        },
        "history": [],
        "findings": [
            {
                "source": f.source,
                "recorded": str(f.recorded),
                "text": f.text,
                "caveat": f.caveat,
            }
            for f in defn.findings
        ],
        "runs_in": _books(papers, defn.runs_in),
    }


def _strategy(defn: StrategyDefinition, papers: Sequence[Session]) -> dict[str, Any]:
    version = defn.version()
    report = validate(defn.engine_config(), defn.mandate)
    reached = version.has_reached
    ladder = _rungs(version.state, reached)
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
        "in_builder": True,
        "parameters": [
            {"label": "Short average", "value": f"{defn.entry.fast} days"},
            {"label": "Long average", "value": f"{defn.entry.slow} days"},
            {"label": "Stop", "value": f"{percent(defn.stop_pct)}% below entry"},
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
        "runs_in": _books(papers, defn.runs_in),
    }


def strategies_payload(papers: Sequence[Session] = ()) -> dict[str, Any]:
    """Every strategy that runs, and the horizons none serves."""
    return {
        "available": True,
        "strategies": [*(_strategy(defn, papers) for defn in LIBRARY), _retirement(papers)],
        "unserved": {mandate.value: why for mandate, why in UNSERVED_HORIZONS.items()},
        "not_built": list(NOT_BUILT),
    }


# ---- the builder's first slice: versions, drafts, comparison, cost --------

_LIBRARY_BY_DIGEST = {d.digest: d for d in LIBRARY}


def _fields(v: StoredVersion) -> list[dict[str, str]]:
    """The definition in words, one row per field the comparison lines up."""
    d = v.definition
    intraday = d.engine_config().timeframes.intraday_enabled
    return [
        {"key": "fast", "label": "Short average", "value": f"{d.entry.fast} days"},
        {"key": "slow", "label": "Long average", "value": f"{d.entry.slow} days"},
        {"key": "stop", "label": "Stop", "value": f"{percent(d.stop_pct)}% below entry"},
        {"key": "mandate", "label": "Horizon", "value": d.mandate.value},
        {"key": "engine", "label": "Engine settings", "value": d.engine_config_name},
        {
            "key": "intraday",
            "label": "Intraday timeframes on",
            "value": ", ".join(intraday) if intraday else "none",
        },
    ]


def _version(v: StoredVersion) -> dict[str, Any]:
    library = _LIBRARY_BY_DIGEST.get(v.digest)
    state = library.version().state if library is not None else StrategyState.DRAFT
    report = validate(v.definition.engine_config(), v.definition.mandate)
    return {
        "name": v.name,
        "version": v.version,
        "digest": v.digest,
        "parent_digest": v.parent_digest,
        "note": v.note,
        "created_at": v.created_at.isoformat(),
        "author": v.author,
        "summary": v.definition.summary,
        "state": state.value,
        "state_label": RUNG_LABELS[state],
        # The version the nightly run builds from is the library's, in code.
        "runs": library is not None and bool(library.runs_in),
        "first_gate": {"passes": report.valid, "findings": len(report.findings)},
        "fields": _fields(v),
        "inputs": {
            "fast": v.definition.entry.fast,
            "slow": v.definition.entry.slow,
            "stop_pct": str(v.definition.stop_pct),
        },
    }


def _cost(ledger: Path | None) -> dict[str, Any]:
    if ledger is None or not ledger.exists():
        return {"available": False, "note": "the trial ledger file is not attached"}
    try:
        cost = trial_cost(ledger)
    except (ValueError, KeyError) as exc:
        # A ledger that does not read is not a count of zero.
        return {"available": False, "note": f"the trial ledger does not read: {exc}"}
    return {
        "available": True,
        "recorded": cost.recorded,
        "next_trial": cost.next_trial,
        "hurdle_now": round(cost.hurdle_now, 4),
        "hurdle_next": round(cost.hurdle_next, 4),
        "source": cost.source,
    }


def builder_payload(store: Path | None, *, writable: bool, ledger: Path | None) -> dict[str, Any]:
    """The store's versions by strategy, what it refused, and the trial cost."""
    versions, problems = load_store(store) if store is not None else ((), ())
    by_name: dict[str, list[dict[str, Any]]] = {}
    for v in versions:
        by_name.setdefault(v.name, []).append(_version(v))
    return {
        "store": {
            "attached": store is not None and store.is_dir(),
            "writable": writable,
            "problems": [{"file": p.path.name, "reason": p.reason} for p in problems],
        },
        "versions": by_name,
        "trial_cost": _cost(ledger),
        "not_composable": list(NOT_COMPOSABLE),
    }


def _find(store: Path, digest: str) -> StoredVersion | None:
    versions, _ = load_store(store)
    return next((v for v in versions if v.digest == digest), None)


def _draft_input(body: dict[str, Any]) -> tuple[DraftInput | None, list[str]]:
    try:
        draft = DraftInput(
            fast=int(body["fast"]),
            slow=int(body["slow"]),
            stop_pct=Decimal(str(body["stop_pct"])),
        )
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None, ["Each field needs a number."]
    return draft, check_inputs(draft)


def check_draft(store: Path, body: dict[str, Any]) -> dict[str, Any]:
    """What saving ``body`` as a draft of its parent would produce, without saving.

    Problems with the inputs, the first gate's answer, the fields that differ
    from the parent, and whether an identical version already exists. Run on
    every change in the editor.
    """
    parent = _find(store, str(body.get("parent", "")))
    if parent is None:
        return {"ok": False, "problems": ["The version it is drafted from is not in the store."]}
    draft, problems = _draft_input(body)
    if draft is None or problems:
        return {"ok": False, "problems": problems}
    defn = replace(
        parent.definition,
        entry=CrossoverEntry(fast=draft.fast, slow=draft.slow),
        stop_pct=draft.stop_pct,
        summary=summary_of(draft.fast, draft.slow, draft.stop_pct),
    )
    report = validate(defn.engine_config(), defn.mandate)
    versions, _ = load_store(store)
    same = next((v for v in versions if v.name == parent.name and v.digest == defn.digest), None)
    differs = [
        label
        for label, before, after in (
            ("Short average", parent.definition.entry.fast, draft.fast),
            ("Long average", parent.definition.entry.slow, draft.slow),
            ("Stop", parent.definition.stop_pct, draft.stop_pct),
        )
        if before != after
    ]
    return {
        "ok": True,
        "problems": [],
        "digest": defn.digest,
        "summary": defn.summary,
        "differs": differs,
        "existing": None if same is None else {"version": same.version, "digest": same.digest},
        "first_gate": {
            "passes": report.valid,
            "findings": [
                {"defect": f.defect.value, "subject": f.subject, "detail": f.detail}
                for f in report.findings
            ],
        },
    }


def save_version(store: Path, body: dict[str, Any], *, now: dt.datetime) -> dict[str, Any]:
    """Save ``body`` as a new draft version. Raises ``ValueError`` in words."""
    parent = _find(store, str(body.get("parent", "")))
    if parent is None:
        raise ValueError("The version it is drafted from is not in the store.")
    draft, problems = _draft_input(body)
    if draft is None or problems:
        raise ValueError(" ".join(problems))
    saved, created = save_draft(store, parent, draft, note=str(body.get("note", "")), now=now)
    return {"created": created, "version": _version(saved)}


def compare_versions(store: Path, a: str, b: str) -> dict[str, Any]:
    """Two versions side by side: the fields that differ, and each one's record.

    No score and no "better" (``STRATEGY_BUILDER.md`` §6). Results would sit
    side by side only from registered trials over one window, and no version
    has one yet, so the comparison says so rather than lining up findings
    measured on different windows.
    """
    left, right = _find(store, a), _find(store, b)
    missing = [d[:12] for d, v in ((a, left), (b, right)) if v is None]
    if left is None or right is None:
        return {"available": False, "note": f"not in the store: {', '.join(missing)}"}
    lf, rf = _fields(left), _fields(right)
    differs = [x["key"] for x, y in zip(lf, rf, strict=True) if x["value"] != y["value"]]

    def side(v: StoredVersion) -> dict[str, Any]:
        library = _LIBRARY_BY_DIGEST.get(v.digest)
        return {
            **_version(v),
            "findings": [
                {
                    "source": f.source,
                    "recorded": str(f.recorded),
                    "text": f.text,
                    "caveat": f.caveat,
                }
                for f in (library.findings if library is not None else ())
            ],
            "trials": [],
        }

    return {
        "available": True,
        "a": side(left),
        "b": side(right),
        "differs": differs,
        "same_strategy": left.name == right.name,
        "results_note": (
            "No registered trial has tested either version, so there are no results to set "
            "side by side. Findings on the library's versions were measured on their own "
            "windows and are not comparable across versions."
        ),
    }
