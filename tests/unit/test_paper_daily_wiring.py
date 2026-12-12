"""The nightly paper step: what it asks for, and that it cannot cost a capture.

`ops/forward_daily.py` is the one piece of Python nobody watches run, so the
step is tested against a stub of the paper script that records the command it
was given -- the shape of the command is where every mistake here would live.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

DAILY = Path(__file__).resolve().parents[2] / "ops" / "forward_daily.py"


def _daily() -> ModuleType:
    spec = importlib.util.spec_from_file_location("forward_daily_under_test", DAILY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _repo(tmp_path: Path, behaviour: str) -> Path:
    """A fake repository whose paper script writes down its argv, then behaves."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "ops").mkdir()
    (repo / "ops" / "forward_universe.txt").write_text("AAA,BBB\n")
    (repo / "ops" / "forward_universe_eodhd.txt").write_text("CCC\n")
    (repo / "scripts" / "paper_live_shape.py").write_text(
        "import json, sys\n"
        f"def main():\n"
        f"    open({str(tmp_path / 'argv.json')!r}, 'w').write(json.dumps(sys.argv))\n"
        f"    {behaviour}\n"
    )
    return repo


def _wire(module: ModuleType, tmp_path: Path, behaviour: str) -> None:
    module.REPO = _repo(tmp_path, behaviour)
    module.OUT = tmp_path / "out"
    module.OUT.mkdir()
    module.PAPER_BACKFILL = module.OUT / "paper_backfill.sqlite"
    module.PAPER_BOOK = module.OUT / "paper_swing.sqlite"
    module.PAPER_BACKFILL.write_bytes(b"")


def test_the_command_continues_one_book_from_a_fixed_start(tmp_path: Path) -> None:
    daily = _daily()
    _wire(daily, tmp_path, "return 0")

    daily.run_paper_session()

    argv = json.loads((tmp_path / "argv.json").read_text())
    value = {argv[i]: argv[i + 1] for i in range(1, len(argv) - 1) if argv[i].startswith("--")}
    assert "--resume" in argv, "every night continues the book"
    assert value["--start"] == daily.PAPER_WARMUP_FROM == "2025-06-02"
    assert value["--decide-from"] == daily.PAPER_DECIDE_FROM == "2026-11-27"
    assert value["--end"] == "latest"
    assert value["--tickers"] == "AAA,BBB,CCC", "every captured name, both vendors"
    forwards = [argv[i + 1] for i, a in enumerate(argv) if a == "--forward"]
    assert forwards == [str(daily.PAPER_BACKFILL), str(daily.OUT / "forward.sqlite")], (
        "backfill first, so the forward record wins a session both hold"
    )


def test_a_paper_refusal_does_not_reach_the_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    daily = _daily()
    _wire(daily, tmp_path, "raise SystemExit(2)")

    daily.run_paper_session()  # must not raise

    assert "book left as it was" in capsys.readouterr().err


def test_a_paper_crash_does_not_reach_the_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    daily = _daily()
    _wire(daily, tmp_path, "raise RuntimeError('boom')")

    daily.run_paper_session()

    assert "the capture stands" in capsys.readouterr().err


def test_without_the_backfill_the_book_is_not_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The splice would raise a hole; saying so plainly is better."""
    daily = _daily()
    _wire(daily, tmp_path, "return 0")
    daily.PAPER_BACKFILL.unlink()

    daily.run_paper_session()

    assert not (tmp_path / "argv.json").exists()
    assert "no backfill" in capsys.readouterr().out


def _every_call(tmp_path: Path, daily: ModuleType, behaviour: str) -> list[dict[str, str]]:
    """Run the night's paper step with a stub that appends each argv."""
    _wire(daily, tmp_path, "return 0")
    calls = tmp_path / "calls.jsonl"
    (daily.REPO / "scripts" / "paper_live_shape.py").write_text(
        "import json, sys\n"
        "def main():\n"
        f"    open({str(calls)!r}, 'a').write(json.dumps(sys.argv) + '\\n')\n"
        f"    {behaviour}\n"
    )
    daily.run_paper_sessions()
    out = []
    for line in calls.read_text().splitlines():
        argv = json.loads(line)
        out.append(
            {argv[i]: argv[i + 1] for i in range(1, len(argv) - 1) if argv[i].startswith("--")}
        )
    return out


def test_three_books_each_in_its_own_record(tmp_path: Path) -> None:
    """Swing, and since 2026-12-12 the two Retirement books (RETIREMENT_PAPER)."""
    daily = _daily()
    calls = _every_call(tmp_path, daily, "return 0")
    assert [c["--strategy"] for c in calls] == ["swing", "retirement-ladder", "retirement-hold"]
    records = [c["--record"] for c in calls]
    assert len(set(records)) == 3, "a refusal in one must not touch another's file"
    assert records[0] == str(daily.PAPER_BOOK)
    assert len({c["--name"] for c in calls}) == 3
    assert [c["--decide-from"] for c in calls[1:]] == ["2026-12-14", "2026-12-14"], (
        "the first session no record held when the Retirement books were registered"
    )
    assert calls[0]["--decide-from"] == "2026-11-27", "the swing book is unchanged"


def test_one_book_failing_does_not_stop_the_next(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    daily = _daily()
    calls = _every_call(tmp_path, daily, "raise RuntimeError('boom')")
    assert len(calls) == 3
    assert capsys.readouterr().err.count("the capture stands") == 3
