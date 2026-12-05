"""Strategy versions as files: written by the builder, never edited in place.

ADR-0041 decision 5. Every version of every strategy is one JSON file under
``strategies/<name>/``, named by its version number and the first twelve
characters of its digest. Saving an edit writes a **new** file at ``DRAFT``
that names its parent's digest and inherits none of its evidence
(``STRATEGY_BUILDER.md`` §5). A file is never rewritten: :func:`save_draft`
opens with ``"x"``, and :func:`load_store` recomputes every digest from the
file's content and reports any file whose content no longer matches its name.

**The nightly run does not read this directory.** It builds from
``tradeit.strategy.library``, in code, and ``tests/unit/test_strategy_store``
pins the library's versions to their files here, so the two cannot drift. The
rejected alternative was the library loading itself from these files, as
ADR-0041's wording first suggested: that would put a directory the dashboard
writes on the decision path, so a saved draft could change what trades. A
draft must never be able to do that without someone deciding it in code.

**What a definition may contain is what the engines can run from one**
(ADR-0041 decision 6): the moving-average crossover's two windows, the stop,
the mandate and the engine settings' name and intraday timeframes. Anything
else in a file is refused rather than ignored, because an ignored field is a
setting that silently does nothing.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from tradeit.portfolio.mandate import Mandate
from tradeit.strategy.library import CrossoverEntry, StrategyDefinition

__all__ = [
    "DEFAULT_ROOT",
    "FORMAT",
    "DraftInput",
    "StoreProblem",
    "StoredVersion",
    "check_inputs",
    "definition_from",
    "definition_to",
    "load_store",
    "save_draft",
]

#: The repository's own store. The dashboard writes here only when started
#: with ``--strategies`` on loopback.
DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "strategies"

#: The file format's version. A reader meeting another refuses the file.
FORMAT = 1

_NAME = re.compile(r"^[a-z0-9_]+$")
_DEFINITION_KEYS = {"mandate", "entry", "stop_pct", "engine"}
_ENTRY_KEYS = {"kind", "fast", "slow"}
_ENGINE_KEYS = {"name", "intraday_enabled"}


@dataclass(frozen=True)
class StoredVersion:
    """One version as its file holds it."""

    name: str
    version: int
    digest: str
    parent_digest: str | None
    title: str
    #: What changed from the parent and why, in the author's words.
    note: str
    created_at: dt.datetime
    #: Who wrote it: the owner from the dashboard, or the seed from code.
    author: str
    definition: StrategyDefinition
    path: Path


@dataclass(frozen=True)
class StoreProblem:
    """A file the store could not read as a version, and why. Reported, not skipped."""

    path: Path
    reason: str


@dataclass(frozen=True)
class DraftInput:
    """What the editor can change today: the crossover's windows and the stop."""

    fast: int
    slow: int
    stop_pct: Decimal


def definition_to(defn: StrategyDefinition) -> dict[str, Any]:
    """The definition's inputs as data -- what a file stores and the digest covers."""
    return {
        "mandate": defn.mandate.value,
        "entry": {"kind": "moving_average_cross", "fast": defn.entry.fast, "slow": defn.entry.slow},
        "stop_pct": str(defn.stop_pct),
        "engine": {
            "name": defn.engine_config_name,
            "intraday_enabled": (
                None if defn.intraday_enabled is None else list(defn.intraday_enabled)
            ),
        },
    }


def percent(fraction: Decimal) -> str:
    """``Decimal("0.08")`` → ``"8"``: no trailing zeros, no exponent."""
    return f"{(fraction * 100).normalize():f}"


def summary_of(fast: int, slow: int, stop_pct: Decimal) -> str:
    return (
        f"Buys when a stock's {fast}-day average price crosses above its {slow}-day "
        f"average, with a stop {percent(stop_pct)}% below the entry."
    )


def definition_from(
    data: Mapping[str, Any], *, name: str, title: str, version: int, parent: str | None
) -> StrategyDefinition:
    """Build a definition from a file's ``definition`` block, refusing unknown fields."""
    _exact(data, _DEFINITION_KEYS, "definition")
    entry = data["entry"]
    engine = data["engine"]
    _exact(entry, _ENTRY_KEYS, "entry")
    _exact(engine, _ENGINE_KEYS, "engine")
    if entry["kind"] != "moving_average_cross":
        raise ValueError(f"entry kind {entry['kind']!r} cannot be run from a definition")
    intraday = engine["intraday_enabled"]
    stop = Decimal(str(data["stop_pct"]))
    fast, slow = int(entry["fast"]), int(entry["slow"])
    return StrategyDefinition(
        name=name,
        title=title,
        mandate=Mandate(data["mandate"]),
        summary=summary_of(fast, slow, stop),
        purpose="",
        entry=CrossoverEntry(fast=fast, slow=slow),
        stop_pct=stop,
        engine_config_name=str(engine["name"]),
        intraday_enabled=None if intraday is None else tuple(str(t) for t in intraday),
        version_number=version,
        parent_digest=parent,
    )


def _exact(data: Mapping[str, Any], keys: set[str], where: str) -> None:
    extra, missing = set(data) - keys, keys - set(data)
    if extra or missing:
        raise ValueError(
            f"{where} has fields {sorted(extra)} it cannot run and lacks {sorted(missing)}"
        )


def _file_name(version: int, digest: str) -> str:
    return f"v{version}-{digest[:12]}.json"


def load_store(root: Path) -> tuple[tuple[StoredVersion, ...], tuple[StoreProblem, ...]]:
    """Every version under ``root``, oldest first per strategy, and every file refused.

    A file is refused when it does not parse, names fields the engines cannot
    run, or **its content's digest is not the one it records or its name
    carries** -- the sign of an edit in place.
    """
    versions: list[StoredVersion] = []
    problems: list[StoreProblem] = []
    if not root.is_dir():
        return (), ()
    for path in sorted(root.glob("*/*.json")):
        try:
            raw = json.loads(path.read_text())
            if raw.get("format") != FORMAT:
                raise ValueError(f"format {raw.get('format')!r}, not {FORMAT}")
            name = str(raw["name"])
            if name != path.parent.name or not _NAME.match(name):
                raise ValueError(f"name {name!r} does not match its folder")
            defn = definition_from(
                raw["definition"],
                name=name,
                title=str(raw["title"]),
                version=int(raw["version"]),
                parent=raw.get("parent_digest"),
            )
            if defn.digest != raw["digest"]:
                raise ValueError(
                    "its content does not match the digest it records: edited in place"
                )
            if path.name != _file_name(defn.version_number, defn.digest):
                raise ValueError(
                    f"its name should be {_file_name(defn.version_number, defn.digest)}"
                )
            versions.append(
                StoredVersion(
                    name=name,
                    version=defn.version_number,
                    digest=defn.digest,
                    parent_digest=raw.get("parent_digest"),
                    title=str(raw["title"]),
                    note=str(raw.get("note", "")),
                    created_at=dt.datetime.fromisoformat(raw["created_at"]),
                    author=str(raw["author"]),
                    definition=defn,
                    path=path,
                )
            )
        except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            problems.append(StoreProblem(path=path, reason=str(exc)))
    versions.sort(key=lambda v: (v.name, v.version))
    seen: dict[tuple[str, int], StoredVersion] = {}
    kept: list[StoredVersion] = []
    for v in versions:
        if (v.name, v.version) in seen:
            problems.append(
                StoreProblem(path=v.path, reason=f"a second version {v.version} of {v.name}")
            )
            continue
        seen[(v.name, v.version)] = v
        kept.append(v)
    return tuple(kept), tuple(problems)


def check_inputs(draft: DraftInput) -> list[str]:
    """What makes a draft unrunnable as typed, in words. Empty when it can run.

    These are the rule's own preconditions, not judgements of a setting: a
    short window must be shorter than the long one, and a stop must lie
    between nothing and everything.
    """
    problems = []
    if draft.fast < 1:
        problems.append("The short average needs at least one day.")
    if draft.slow <= draft.fast:
        problems.append("The long average must cover more days than the short one.")
    if not Decimal(0) < draft.stop_pct < Decimal(1):
        problems.append("The stop must be more than 0% and less than 100% below the entry.")
    return problems


def save_draft(
    root: Path,
    parent: StoredVersion,
    draft: DraftInput,
    *,
    note: str,
    now: dt.datetime,
    author: str = "owner, from the dashboard",
) -> tuple[StoredVersion, bool]:
    """Write ``draft`` as the next version of ``parent``'s strategy, at ``DRAFT``.

    Returns the version and whether it was newly written. A draft identical
    to any existing version of the strategy is not written again; that
    version is returned instead. The engine settings and mandate are the
    parent's: the editor cannot change them (``STRATEGY_BUILDER.md`` §11.1).
    """
    problems = check_inputs(draft)
    if problems:
        raise ValueError(" ".join(problems))
    if not note.strip():
        raise ValueError("Say what changed from the version it is drafted from, and why.")
    existing, _ = load_store(root)
    family = [v for v in existing if v.name == parent.name]
    number = max((v.version for v in family), default=0) + 1
    defn = replace(
        parent.definition,
        entry=CrossoverEntry(fast=draft.fast, slow=draft.slow),
        stop_pct=draft.stop_pct,
        summary=summary_of(draft.fast, draft.slow, draft.stop_pct),
        version_number=number,
        parent_digest=parent.digest,
    )
    for v in family:
        if v.digest == defn.digest:
            return v, False
    body = {
        "format": FORMAT,
        "name": parent.name,
        "version": number,
        "digest": defn.digest,
        "parent_digest": parent.digest,
        "title": parent.title,
        "note": note.strip(),
        "created_at": now.isoformat(),
        "author": author,
        "definition": definition_to(defn),
    }
    folder = root / parent.name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _file_name(number, defn.digest)
    # "x": never overwrite. Two saves racing for one number fail loudly.
    with open(path, "x") as handle:
        json.dump(body, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    stored, _ = load_store(root)
    return next(v for v in stored if v.path == path), True
