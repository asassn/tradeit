"""Strategy versions as files (ADR-0041 decision 5).

Pinned: the library's versions are their files here, digest for digest, so
the code the nightly run reads and the files the builder reads cannot drift;
a file edited in place is refused by name rather than read; a field the
engines cannot run is refused rather than ignored; a saved draft is a new
version at the next number, naming its parent, and never overwrites one; an
identical draft is not written twice; and inputs the rule cannot run are
refused in words.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from tradeit.strategy.library import LIBRARY, SWING_BASELINE
from tradeit.strategy.store import (
    DEFAULT_ROOT,
    DraftInput,
    check_inputs,
    load_store,
    save_draft,
)

NOW = dt.datetime(2026, 12, 4, 12, tzinfo=dt.UTC)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(DEFAULT_ROOT, tmp_path / "strategies")
    return tmp_path / "strategies"


def test_the_repository_store_reads_clean() -> None:
    versions, problems = load_store(DEFAULT_ROOT)
    assert problems == ()
    assert versions


def test_every_library_version_is_its_file_digest_for_digest() -> None:
    versions, _ = load_store(DEFAULT_ROOT)
    by_digest = {v.digest: v for v in versions}
    for defn in LIBRARY:
        stored = by_digest[defn.digest]
        assert stored.version == defn.version_number
        assert stored.parent_digest == defn.parent_digest
        assert stored.definition.parameters() == defn.parameters()
    # Version 1 is in the store too, as the parent the library names.
    assert SWING_BASELINE.parent_digest in by_digest
    assert by_digest[SWING_BASELINE.parent_digest].version == 1


def test_a_file_edited_in_place_is_refused_by_name(root: Path) -> None:
    path = next(root.glob("ma_cross_baseline/v2-*.json"))
    body = json.loads(path.read_text())
    body["definition"]["entry"]["fast"] = 20
    path.write_text(json.dumps(body))
    versions, problems = load_store(root)
    assert [p.path for p in problems] == [path]
    assert "edited in place" in problems[0].reason
    assert all(v.path != path for v in versions)


def test_a_field_the_engines_cannot_run_is_refused_not_ignored(root: Path) -> None:
    path = next(root.glob("ma_cross_baseline/v2-*.json"))
    body = json.loads(path.read_text())
    body["definition"]["patterns"] = ["bull_flag"]
    path.write_text(json.dumps(body))
    (problem,) = load_store(root)[1]
    assert "cannot run" in problem.reason and "patterns" in problem.reason


def test_a_draft_is_the_next_version_naming_its_parent(root: Path) -> None:
    versions, _ = load_store(root)
    parent = next(v for v in versions if v.digest == SWING_BASELINE.digest)
    draft, created = save_draft(
        root, parent, DraftInput(20, 100, Decimal("0.1")), note="shorter windows", now=NOW
    )
    assert created and draft.version == 3 and draft.parent_digest == parent.digest
    assert draft.digest != parent.digest
    # The engine settings and mandate are the parent's: the editor cannot touch them.
    assert draft.definition.engine_config().digest == parent.definition.engine_config().digest
    assert draft.definition.mandate is parent.definition.mandate
    assert draft.path.name == f"v3-{draft.digest[:12]}.json"
    assert load_store(root)[1] == ()


def test_an_identical_draft_is_not_written_twice(root: Path) -> None:
    versions, _ = load_store(root)
    parent = next(v for v in versions if v.digest == SWING_BASELINE.digest)
    same, created = save_draft(
        root, parent, DraftInput(50, 200, Decimal("0.08")), note="no change", now=NOW
    )
    assert not created and same.digest == parent.digest
    first, _ = save_draft(root, parent, DraftInput(20, 100, Decimal("0.1")), note="a", now=NOW)
    again, created = save_draft(
        root, parent, DraftInput(20, 100, Decimal("0.1")), note="b", now=NOW
    )
    assert not created and again.path == first.path
    assert len(list(root.glob("ma_cross_baseline/*.json"))) == 3


def test_a_draft_needs_its_reason_and_runnable_inputs(root: Path) -> None:
    versions, _ = load_store(root)
    parent = versions[-1]
    with pytest.raises(ValueError, match="what changed"):
        save_draft(root, parent, DraftInput(20, 100, Decimal("0.1")), note=" ", now=NOW)
    with pytest.raises(ValueError, match="long average"):
        save_draft(root, parent, DraftInput(100, 100, Decimal("0.1")), note="x", now=NOW)
    assert check_inputs(DraftInput(0, 5, Decimal("1"))) == [
        "The short average needs at least one day.",
        "The stop must be more than 0% and less than 100% below the entry.",
    ]
