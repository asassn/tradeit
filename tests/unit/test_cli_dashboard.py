"""The wrapper that starts Phase 10's service.

`RUNBOOK.md` documented the start command and then explained, correctly, that
``create_app`` takes the record's DSN and has no default *"so a wrapper is
needed to pass one"*. The wrapper did not exist, so the documented command
raised ``TypeError`` and there was no way to start the service at all. These
tests hold the three properties that make the wrapper worth having rather than
a thin alias for ``uvicorn``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tradeit.cli_dashboard import LOOPBACK, _sqlite_url, add_dashboard_commands, cmd_dashboard
from tradeit.storage.tables import Base


def _args(**overrides: object) -> argparse.Namespace:
    base: dict[str, object] = {
        "record": "",
        "corpus": None,
        "forward": None,
        # The plan's declared portfolios. None is the real argparse default,
        # so a test that omitted it would exercise a Namespace the command can
        # never actually receive.
        "declaration": None,
        "paper": None,
        # None reads the yearly tests from the decision record itself.
        "walkforward": None,
        # The builder's store. None, the real default, shows it read-only.
        "strategies": None,
        "notifications": None,
        "host": LOOPBACK,
        "port": 8000,
        "log_level": "info",
    }
    base.update(overrides)
    return argparse.Namespace(**base)


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Capture what would have been served instead of serving it."""
    calls: list[dict[str, Any]] = []

    def fake_run(app: object, **kwargs: object) -> None:
        calls.append({"app": app, **kwargs})

    import uvicorn

    monkeypatch.setattr(uvicorn, "run", fake_run)
    return calls


@pytest.fixture
def a_record(tmp_path: Path) -> Path:
    path = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{path}", future=True))
    return path


def test_the_record_argument_is_required() -> None:
    """No default, inherited from `create_app`'s own reasoning: the record and
    the corpus are different databases and there is more than one record, so a
    default would serve whichever happened to be configured."""
    parser = argparse.ArgumentParser()
    add_dashboard_commands(parser.add_subparsers())
    with pytest.raises(SystemExit):
        parser.parse_args(["dashboard"])


def test_a_path_that_does_not_exist_is_refused_rather_than_created(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], served: list[dict[str, Any]]
) -> None:
    """**SQLite creates an empty database on connect**, so a mistyped path
    would otherwise start a service that runs cleanly and answers every route
    with nothing -- which reads exactly like a record in which nothing
    happened. That is the single most misleading thing this service can do,
    and it is checked before the server starts rather than at the first
    request.
    """
    missing = tmp_path / "typo.sqlite"
    assert cmd_dashboard(_args(record=str(missing))) == 2
    assert "no record at" in capsys.readouterr().err
    assert not missing.exists(), "a refused path must not leave a database behind"
    assert served == []


def test_an_existing_record_is_served(a_record: Path, served: list[dict[str, Any]]) -> None:
    """The companion to the test above, so neither can go vacuous: a wrapper
    that refused everything would pass that one on its own."""
    assert cmd_dashboard(_args(record=str(a_record))) == 0
    assert len(served) == 1
    assert served[0]["host"] == LOOPBACK


def test_a_full_dsn_is_passed_through_rather_than_treated_as_a_path(
    served: list[dict[str, Any]],
) -> None:
    """The record may be Postgres. A DSN run through `Path.exists` would be
    refused as a missing file."""
    assert cmd_dashboard(_args(record="sqlite:///:memory:")) == 0
    assert len(served) == 1


def test_binding_beyond_loopback_says_what_it_exposes(
    a_record: Path, capsys: pytest.CaptureFixture[str], served: list[dict[str, Any]]
) -> None:
    """The flag exists -- a wrapper that forbade it would be worked around by
    calling uvicorn directly -- but the default is loopback and anything else
    names what is being exposed. The service is read-only and cannot trade,
    and nothing authenticates it."""
    assert cmd_dashboard(_args(record=str(a_record), host="0.0.0.0")) == 0
    err = capsys.readouterr().err
    assert "0.0.0.0" in err
    assert "nothing authenticates it" in err
    assert served[0]["host"] == "0.0.0.0"


def test_the_loopback_default_raises_no_warning(
    a_record: Path, capsys: pytest.CaptureFixture[str], served: list[dict[str, Any]]
) -> None:
    """Or the warning is noise and stops being read."""
    assert cmd_dashboard(_args(record=str(a_record))) == 0
    assert "warning" not in capsys.readouterr().err


def test_a_relative_record_resolves_against_the_working_directory(tmp_path: Path) -> None:
    """`sqlite:///` with a relative path is relative to the working directory
    and `sqlite:////` with one is relative to the filesystem root, and the
    error when it is wrong never names the path it tried. Resolving first
    removes the distinction."""
    url = _sqlite_url(Path("record.sqlite"))
    assert url.startswith("sqlite:////")
    assert url.endswith("/record.sqlite")
    del tmp_path


def test_a_missing_web_server_explains_the_optional_extra(
    monkeypatch: pytest.MonkeyPatch, a_record: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The research path is deliberately runnable without a web framework, so
    the dependency is an optional extra and its absence is a normal state to
    land in rather than a broken install."""
    import builtins

    real_import = builtins.__import__

    def refuse(name: str, *args: object, **kwargs: object) -> Any:
        if name == "uvicorn":
            raise ModuleNotFoundError("No module named 'uvicorn'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)
    assert cmd_dashboard(_args(record=str(a_record))) == 2
    assert '".[api]"' in capsys.readouterr().err


def test_the_command_is_registered_on_the_cli() -> None:
    """The defect this whole module fixes was that nothing could start the
    service. A wrapper nobody can reach would reproduce it exactly."""
    from tradeit.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["dashboard"])  # required --record
    args = parser.parse_args(["dashboard", "--record", "x.sqlite"])
    assert args.func is cmd_dashboard


# ---------------------------------------------------------------------------
# The declared portfolios
#
# A plan needs holdings, and nothing in this repository writes a `portfolios`
# or `positions` row, so the operator declares them in a file. It is validated
# before the server starts for the same reason the record is: a declaration
# that only refuses when the home page is opened reads as a broken dashboard
# rather than as a file with a missing stop in it.
# ---------------------------------------------------------------------------


def test_without_a_declaration_the_plan_is_reported_disabled(
    tmp_path: Path, served: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    a_record = tmp_path / "record.sqlite"
    a_record.touch()

    assert cmd_dashboard(_args(record=str(a_record))) == 0

    assert "portfolio: none -- the plan is disabled" in capsys.readouterr().out


def test_a_missing_declaration_file_is_refused_before_serving(
    tmp_path: Path, served: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    a_record = tmp_path / "record.sqlite"
    a_record.touch()

    assert cmd_dashboard(_args(record=str(a_record), declaration=str(tmp_path / "gone.json"))) == 2

    assert served == [], "nothing should be served"
    err = capsys.readouterr().err
    assert "declaration refused" in err
    assert "no declaration at" in err, "and it names the path that was tried"


def test_a_declaration_that_cannot_be_read_is_refused_before_serving(
    tmp_path: Path, served: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    """**Refused at startup, not at the first request.**

    A missing stop is a fact about the file. Surfacing it only when somebody
    opens the page makes it look like the dashboard is broken.
    """
    a_record = tmp_path / "record.sqlite"
    a_record.touch()
    bad = tmp_path / "declaration.json"
    bad.write_text(json.dumps({"portfolios": [{"mandate": "swing"}]}))

    assert cmd_dashboard(_args(record=str(a_record), declaration=str(bad))) == 2

    assert served == []
    assert "declaration refused" in capsys.readouterr().err


def test_a_valid_declaration_names_the_horizons_it_will_plan(
    tmp_path: Path, served: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    a_record = tmp_path / "record.sqlite"
    a_record.touch()
    good = tmp_path / "declaration.json"
    good.write_text(
        json.dumps(
            {
                "portfolios": [
                    {
                        "mandate": "swing",
                        "equity": "100000",
                        "cash": "40000",
                        "universe": ["IBM"],
                        "warmup_from": "2014-01-02",
                        "as_of": "2015-11-27",
                        "score_range": {"lower": 0.0, "upper": 0.5},
                        "holdings": [],
                    }
                ]
            }
        )
    )

    assert cmd_dashboard(_args(record=str(a_record), declaration=str(good))) == 0

    out = capsys.readouterr().out
    assert "portfolio:" in out
    assert "(swing)" in out, "which horizons will be planned is part of what is being served"


def test_a_missing_paper_book_is_refused_rather_than_created(
    a_record: Path, tmp_path: Path, served: list[dict[str, Any]]
) -> None:
    """An empty book would read as one that holds nothing."""
    missing = tmp_path / "paper_swing.sqlite"

    assert cmd_dashboard(_args(record=str(a_record), paper=[str(missing)])) == 2
    assert not missing.exists()
    assert served == []


def test_the_paper_book_is_opened_read_only(
    a_record: Path, tmp_path: Path, served: list[dict[str, Any]]
) -> None:
    """The nightly run is the book's only writer."""
    book = tmp_path / "paper_swing.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{book}", future=True))

    # A list: `--paper` is repeatable (2026-12-13), so argparse hands one over.
    assert cmd_dashboard(_args(record=str(a_record), paper=[str(book)])) == 0
    factory = served[0]["app"].state.paper_factory
    with factory() as session, pytest.raises(Exception, match="readonly"):
        session.execute(text("create table intruder (x int)"))


def test_every_paper_book_is_attached_read_only_and_shown(
    a_record: Path, tmp_path: Path, served: list[dict[str, Any]]
) -> None:
    """The Retirement books follow the swing book; Today lists all three apart."""
    from fastapi.testclient import TestClient

    from tradeit.core.enums import TradingMode
    from tradeit.observability.portfolio_record import record_portfolio

    paths = []
    for filename, name in (
        ("paper_swing.sqlite", "swing-paper"),
        ("paper_retirement_ladder.sqlite", "retirement-ladder-paper"),
        ("paper_retirement_hold.sqlite", "retirement-hold-paper"),
    ):
        path = tmp_path / filename
        engine = create_engine(f"sqlite:///{path}", future=True)
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            record_portfolio(
                session,
                name=name,
                mode=TradingMode.PAPER,
                initial_capital=Decimal(100000),
                inception_date=dt.date(2026, 12, 14),
                broker_account_ref="live-shape",
                strategy_id=None,
            )
            session.commit()
        paths.append(str(path))

    assert cmd_dashboard(_args(record=str(a_record), paper=paths)) == 0
    books = TestClient(served[0]["app"]).get("/paper").json()["portfolios"]
    assert [(b["name"], b["horizon"], b["role"]) for b in books] == [
        ("swing-paper", "swing", "strategy"),
        ("retirement-ladder-paper", "retirement", "strategy"),
        ("retirement-hold-paper", "retirement", "yardstick"),
    ]
    assert all(b["recorded"] is False for b in books), "none has closed a session yet"


def _writable(app: Any) -> bool:
    """Whether the served app would save a draft, asked through its own route."""
    from fastapi.testclient import TestClient

    return TestClient(app).get("/strategies").json()["store"]["writable"]


def test_a_store_makes_drafts_saveable_on_loopback_only(
    a_record: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    served: list[dict[str, Any]],
) -> None:
    """The one directory the service may write, and only from this machine: a
    draft saved from elsewhere would be a write nobody here decided."""
    store = tmp_path / "strategies"
    store.mkdir()
    assert cmd_dashboard(_args(record=str(a_record), strategies=str(store))) == 0
    assert _writable(served[-1]["app"]) is True
    assert cmd_dashboard(_args(record=str(a_record))) == 0
    assert _writable(served[-1]["app"]) is False
    assert cmd_dashboard(_args(record=str(a_record), strategies=str(store), host="0.0.0.0")) == 0
    assert "--strategies ignored off loopback" in capsys.readouterr().err
    assert _writable(served[-1]["app"]) is False
    assert cmd_dashboard(_args(record=str(a_record), strategies=str(tmp_path / "nope"))) == 2


def test_the_yearly_tests_are_read_from_their_own_record(
    a_record: Path, tmp_path: Path, served: list[dict[str, Any]]
) -> None:
    """The decisions and the yearly tests live in different files.

    With one connection for both, whichever file was served, the other half
    read as never run.
    """
    from fastapi.testclient import TestClient

    tests = tmp_path / "robustness.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{tests}", future=True))

    assert cmd_dashboard(_args(record=str(a_record), walkforward=str(tests))) == 0
    health = TestClient(served[0]["app"]).get("/health").json()
    assert health["record"].endswith("record.sqlite")
    assert health["walkforward"].endswith("robustness.sqlite")


def test_a_missing_walkforward_record_is_refused_rather_than_created(
    a_record: Path, tmp_path: Path, served: list[dict[str, Any]]
) -> None:
    missing = tmp_path / "robustness.sqlite"

    assert cmd_dashboard(_args(record=str(a_record), walkforward=str(missing))) == 2
    assert not missing.exists()
    assert served == []


PHONE_AGENT = Path(__file__).resolve().parents[2] / "ops" / "com.tradeit.phone-dashboard.plist"


def _phone_agent() -> dict[str, Any]:
    import plistlib

    # Python's parser is strict where Apple's is not, so a double hyphen in a
    # comment fails here rather than never.
    with PHONE_AGENT.open("rb") as handle:
        loaded: dict[str, Any] = plistlib.load(handle)
    return loaded


def _phone_args() -> argparse.Namespace:
    program = _phone_agent()["ProgramArguments"]
    assert program[0].endswith("/.venv/bin/python"), "a shell wrapper cannot read ~/Documents"
    assert program[1:3] == ["-m", "tradeit.cli"]
    parser = argparse.ArgumentParser()
    add_dashboard_commands(parser.add_subparsers())
    return parser.parse_args(program[3:])


def test_the_phone_copy_is_bound_to_loopback_and_cannot_save_a_draft() -> None:
    """Behind Tailscale, loopback no longer means "somebody at this machine".

    ``cmd_dashboard`` allows drafts when it binds to loopback, and the phone's
    requests arrive on loopback. So the job must leave the store out: that
    argument is the only thing between a phone and a write to ``strategies/``.
    """
    args = _phone_args()

    assert args.host == LOOPBACK
    assert args.strategies is None


def test_the_phone_copy_attaches_what_the_screens_need() -> None:
    """Parsed by the real command, so a renamed flag fails here, not at login."""
    args = _phone_args()

    for given in (args.record, args.walkforward, args.corpus, args.forward, args.declaration):
        # launchd's working directory is not the operator's shell.
        assert Path(given).is_absolute()
    # The first is the swing book; the Retirement ones follow it.
    assert [Path(book).name for book in args.paper] == [
        "paper_swing.sqlite",
        "paper_retirement_ladder.sqlite",
        "paper_retirement_hold.sqlite",
    ]


def test_the_phone_copy_comes_back_after_a_login_or_a_stop() -> None:
    agent = _phone_agent()

    assert agent["RunAtLoad"] is True
    assert agent["KeepAlive"] is True
    # A missing file exits at once; without this it would be retried in a loop.
    assert agent["ThrottleInterval"] >= 30
    assert agent["StandardErrorPath"].endswith(".err")


def test_a_copy_without_a_store_refuses_a_draft(
    a_record: Path, served: list[dict[str, Any]]
) -> None:
    from fastapi.testclient import TestClient

    assert cmd_dashboard(_args(record=str(a_record))) == 0
    answer = TestClient(served[0]["app"]).post("/strategies/drafts", json={})

    # 403, not merely unsuccessful: an unreadable body would also be refused.
    assert answer.status_code == 403
