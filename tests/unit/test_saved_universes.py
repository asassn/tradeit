"""The universe every 2026-10 decision and robustness record ran on.

It existed only in a deleted scratch file while the records kept its first 64
characters, so a re-run read the prefix as the universe and reproduced
nothing (docs/SPLIT_FIX_RERUN_2026-11-29.md). Saved, it must stay the list the
records name: 195 distinct names whose sorted join begins with exactly the
prefix they stored.
"""

from __future__ import annotations

from pathlib import Path

UNIVERSE = Path(__file__).resolve().parents[2] / "scripts/universes/sic_coverage_195.txt"
STORED_PREFIX = "A,AAL,AAON,AAPL,AB,ABAX,ABCB,ABM,ABT,ACCS,ACER,ACFN,ACH,ACHV,ACI"


def _names() -> list[str]:
    body = "".join(
        line.strip() for line in UNIVERSE.read_text().splitlines() if not line.startswith("#")
    )
    return body.split(",")


def test_it_is_195_distinct_names() -> None:
    names = _names()
    assert len(names) == 195
    assert len(set(names)) == 195
    assert all(name and name == name.strip().upper() for name in names)


def test_it_begins_with_what_the_records_stored() -> None:
    assert len(STORED_PREFIX) == 64
    assert ",".join(sorted(_names()))[:64] == STORED_PREFIX
