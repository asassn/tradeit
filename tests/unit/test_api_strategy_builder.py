"""The builder's first slice through the API (STRATEGY_BUILDER.md §11).

Pinned: every stored version is listed under its strategy with its stage and
gate; the cost of testing is read from the ledger file; checking a draft saves
nothing and says what differs, what the gate says and whether an identical
version exists; saving is refused unless the service was started writable,
and when it is, writes a new version and never a second copy; comparison
names the differing fields and no winner; a refused file is reported; and
nothing in the slice can produce a result, so the payload says testing is not
built.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from tradeit.api import create_app
from tradeit.storage.tables import Base
from tradeit.strategy.library import SWING_BASELINE
from tradeit.strategy.store import DEFAULT_ROOT

V2 = SWING_BASELINE.digest
V1 = SWING_BASELINE.parent_digest
assert V1 is not None


def _client(tmp_path: Path, *, writable: bool = False, store: Path | None = None) -> TestClient:
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    root = store or DEFAULT_ROOT
    return TestClient(
        create_app(f"sqlite:///{record}", strategies=root, strategies_writable=writable)
    )


@pytest.fixture
def store(tmp_path: Path) -> Path:
    shutil.copytree(DEFAULT_ROOT, tmp_path / "strategies")
    return tmp_path / "strategies"


def test_every_stored_version_is_listed_with_its_stage(tmp_path: Path) -> None:
    got = _client(tmp_path).get("/strategies").json()
    versions = {v["digest"]: v for v in got["versions"]["ma_cross_baseline"]}
    assert versions[V2]["state"] == "validated" and versions[V2]["runs"] is True
    # Version 1 failed its own gate (4h) and was replaced; it is shown, not hidden.
    assert versions[V1]["state"] == "draft" and versions[V1]["first_gate"]["passes"] is False
    assert got["store"] == {"attached": True, "writable": False, "problems": []}
    assert any("short" in t for t in got["not_composable"])
    assert any("Testing a version" in t for t in got["not_built"])


def test_the_cost_of_testing_is_read_from_the_ledger(tmp_path: Path) -> None:
    cost = _client(tmp_path).get("/strategies").json()["trial_cost"]
    assert cost["available"] is True
    assert cost["next_trial"] == cost["recorded"] + 1
    assert cost["recorded"] == 146 and cost["hurdle_next"] == 2.6633


def test_checking_a_draft_saves_nothing_and_says_what_it_would_be(
    tmp_path: Path, store: Path
) -> None:
    client = _client(tmp_path, store=store)
    before = sorted(store.rglob("*.json"))
    got = client.post(
        "/strategies/check", json={"parent": V2, "fast": 20, "slow": 200, "stop_pct": "0.08"}
    ).json()
    assert got["ok"] and got["differs"] == ["Short average"] and got["existing"] is None
    assert got["first_gate"]["passes"] is True
    assert "20-day average" in got["summary"]
    same = client.post(
        "/strategies/check", json={"parent": V2, "fast": 50, "slow": 200, "stop_pct": "0.08"}
    ).json()
    assert same["existing"] == {"version": 2, "digest": V2}
    bad = client.post(
        "/strategies/check", json={"parent": V2, "fast": 200, "slow": 50, "stop_pct": "2"}
    ).json()
    assert not bad["ok"] and len(bad["problems"]) == 2
    assert sorted(store.rglob("*.json")) == before


def test_saving_is_refused_unless_the_service_is_writable(tmp_path: Path, store: Path) -> None:
    response = _client(tmp_path, store=store).post(
        "/strategies/drafts",
        json={"parent": V2, "fast": 20, "slow": 100, "stop_pct": "0.1", "note": "x"},
    )
    assert response.status_code == 403 and "--strategies" in response.json()["detail"]
    assert len(list(store.rglob("*.json"))) == 2


def test_saving_writes_a_new_version_once(tmp_path: Path, store: Path) -> None:
    client = _client(tmp_path, store=store, writable=True)
    body: dict[str, Any] = {
        "parent": V2,
        "fast": 20,
        "slow": 100,
        "stop_pct": "0.1",
        "note": "shorter windows",
    }
    first = client.post("/strategies/drafts", json=body).json()
    assert first["created"] is True and first["version"]["version"] == 3
    assert first["version"]["state"] == "draft" and first["version"]["parent_digest"] == V2
    again = client.post("/strategies/drafts", json={**body, "note": "again"}).json()
    assert again["created"] is False and again["version"]["digest"] == first["version"]["digest"]
    assert len(list(store.rglob("*.json"))) == 3
    missing = client.post("/strategies/drafts", json={**body, "fast": 30, "note": ""})
    assert missing.status_code == 422 and "what changed" in missing.json()["detail"]


def test_comparison_names_the_differences_and_no_winner(tmp_path: Path) -> None:
    got = _client(tmp_path).get("/strategies/compare", params={"a": V1, "b": V2}).json()
    assert got["available"] and got["differs"] == ["intraday"]
    assert got["a"]["version"] == 1 and got["b"]["version"] == 2
    assert got["b"]["findings"] and got["a"]["findings"] == []
    assert "not comparable" in got["results_note"]
    assert not {"score", "winner", "better", "rank"} & set(got)
    gone = _client(tmp_path).get("/strategies/compare", params={"a": V1, "b": "nope"}).json()
    assert gone["available"] is False and "nope" in gone["note"]


def test_a_file_the_store_refuses_is_reported(tmp_path: Path, store: Path) -> None:
    path = next(store.glob("ma_cross_baseline/v1-*.json"))
    body = json.loads(path.read_text())
    body["definition"]["stop_pct"] = "0.5"
    path.write_text(json.dumps(body))
    got = _client(tmp_path, store=store).get("/strategies").json()
    (problem,) = got["store"]["problems"]
    assert problem["file"] == path.name and "edited in place" in problem["reason"]
