"""The nightly text: what it says, when it stays quiet, and what it cannot break.

Nothing here can message anybody: every test of the job replaces `send_text` or
`subprocess.run`.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tradeit.api.nightly_text import NEWS_AT_MOST, LastText, compose

#: 22:15 in New York on Tuesday 15 December 2026, just after the nightly run.
NOW = dt.datetime(2026, 12, 16, 3, 15, tzinfo=dt.UTC)
DAYS = ["2026-12-11", "2026-12-14", "2026-12-15"]
TOLD = LastText(
    at=NOW - dt.timedelta(days=1), sessions={"swing": "2026-12-14", "hold": "2026-12-14"}
)


def portfolio(**over: Any) -> dict[str, Any]:
    days = over.pop("days", DAYS)
    return {
        "name": "swing",
        "title": "Swing portfolio",
        "role": "strategy",
        "recorded": True,
        "last_session": days[-1],
        "equity": 99_000.0,
        "equity_history": [
            {"session": d, "equity": e}
            for d, e in zip(days, (102_000.0, 100_000.0, 99_000.0), strict=False)
        ],
        "benchmark": {
            "history": [
                {"session": d, "level": v} for d, v in zip(days, (1.0, 1.0, 0.98), strict=False)
            ]
        },
        "in_flight": [],
        "announcements": {"items": [], "unchecked": []},
        **over,
    }


def trade(reference: str, side: str, price: float = 10.0, why: str | None = None) -> dict[str, Any]:
    return {"reference": reference, "side": side, "price": price, "why": why}


def said(*portfolios: dict[str, Any], **over: Any) -> str:
    text = compose(
        portfolios,
        over.pop("filled", {}),
        last=over.pop("last", TOLD),
        now=over.pop("now", NOW),
        **over,
    )
    assert text is not None
    return text.body


# --- what it says ------------------------------------------------------------


def test_the_days_move_is_never_given_without_holding_every_stock() -> None:
    body = said(portfolio())
    assert "Tue 15 Dec close" in body
    assert "Swing portfolio: down 1.0%, to $99,000." in body
    assert "Holding every stock it picks from: down 2.0%." in body


def test_an_unknown_comparison_is_said_rather_than_shown_as_flat() -> None:
    body = said(portfolio(benchmark={"available": False}))
    assert "No comparison with holding every stock tonight." in body
    assert "flat" not in body


def test_a_move_that_rounds_to_nothing_is_flat() -> None:
    points = [{"session": d, "equity": e} for d, e in zip(DAYS, (1.0, 1e5, 1e5 + 1), strict=True)]
    assert "Swing portfolio: flat," in said(portfolio(equity_history=points))


def test_a_sale_says_why_and_at_what_price() -> None:
    filled = {"swing": [trade("CLX", "buy"), trade("FLS", "sell", 78.429, "its stop loss was hit")]}
    body = said(portfolio(), filled=filled)
    assert "Bought CLX." in body
    assert "Sold FLS at $78.43: its stop loss was hit." in body


def test_a_dozen_purchases_are_counted_not_listed() -> None:
    body = said(portfolio(), filled={"swing": [trade(f"T{i}", "buy") for i in range(12)]})
    assert "Bought 12 stocks." in body
    assert "T3" not in body


def test_what_happens_at_the_next_open_is_said() -> None:
    waiting = [{"reference": "GD", "side": "buy"}, {"reference": "CSL", "side": "sell"}]
    assert "At the next open: buys GD and sells CSL." in said(portfolio(in_flight=waiting))


def test_after_a_missed_night_it_covers_every_close_since_the_last_text() -> None:
    """Mutant: always compare with the close before. Caught: 1.0%, not 2.9%."""
    body = said(portfolio(), last=LastText(at=NOW, sessions={"swing": "2026-12-11"}))
    assert "down 2.9% over 2 trading days, to $99,000." in body


def test_the_yardstick_is_not_reported_as_a_portfolio() -> None:
    hold = portfolio(name="hold", title="Retirement yardstick", role="yardstick")
    assert "yardstick" not in said(portfolio(), hold)


def test_one_announcement_held_twice_is_told_once_and_an_old_one_not_at_all() -> None:
    def item(ref: str, seen: dt.datetime) -> dict[str, Any]:
        return {
            "reference": ref,
            "says": ["Financial results"],
            "url": f"https://sec/{ref}",
            "first_seen_at": seen.isoformat(),
        }

    news = {"items": [item("ALK", NOW), item("CNA", NOW - dt.timedelta(days=2))], "unchecked": []}
    other = portfolio(name="retire", title="Retirement portfolio", announcements=news)
    body = said(portfolio(announcements=news), other)
    assert body.count("ALK: Financial results.") == 1
    assert "CNA" not in body


def test_a_busy_night_of_news_is_cut_and_says_so() -> None:
    items = [
        {"reference": f"T{i}", "says": ["x"], "url": str(i), "first_seen_at": NOW.isoformat()}
        for i in range(NEWS_AT_MOST + 3)
    ]
    body = said(portfolio(announcements={"items": items, "unchecked": []}))
    assert "And 3 more, in TradeIt." in body


# --- when it speaks ----------------------------------------------------------


def test_a_night_with_nothing_new_sends_nothing() -> None:
    """A Saturday: the last close was told on Friday."""
    told = LastText(at=NOW, sessions={"swing": DAYS[-1]})
    assert compose([portfolio()], {}, last=told, now=NOW) is None


def test_a_portfolio_left_behind_is_reported_the_same_night_and_first() -> None:
    """Mutant: ask `due_sessions_after` with its own twelve-hour wait. Caught.

    The screens wait until morning to call a session missing. Read at 22:15
    with that wait, the failure would be told a day late.
    """
    body = said(portfolio(days=DAYS[:2], equity=100_000.0))
    wrong = body.index("SOMETHING WENT WRONG")
    assert "Swing portfolio was not updated: it is 1 trading day behind, at Mon 14 Dec." in body
    assert "to $100,000" not in body[wrong:], "an old close must not be told again as tonight's"


def test_a_run_before_the_close_does_not_call_today_missing() -> None:
    midday = dt.datetime(2026, 12, 16, 17, 0, tzinfo=dt.UTC)
    told = LastText(at=NOW, sessions={"swing": DAYS[-1]})
    assert compose([portfolio()], {}, last=told, now=midday) is None


def test_a_problem_is_told_even_when_nothing_else_is_new() -> None:
    told = LastText(at=NOW, sessions={"swing": DAYS[-1]})
    body = said(portfolio(), last=told, problems=["The price download did not finish cleanly."])
    assert "SOMETHING WENT WRONG\nThe price download did not finish cleanly." in body


def test_companies_the_sec_did_not_answer_for_are_a_problem() -> None:
    body = said(portfolio(announcements={"items": [], "unchecked": ["CNA"]}))
    assert "The SEC has not answered for two days about CNA." in body


# --- the job -----------------------------------------------------------------


@pytest.fixture
def daily(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "ops" / "forward_daily.py"
    spec = importlib.util.spec_from_file_location("forward_daily_text_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.REPO = tmp_path  # no .env here, so no real recipient can be loaded
    module.BACKUPS = tmp_path
    module.TEXT_STATE = tmp_path / "nightly_text.json"
    (tmp_path / "forward-now.sqlite").write_bytes(b"")
    monkeypatch.setitem(os.environ, module.TEXT_TO, "owner@example.com")

    def never(*_: object, **__: object) -> None:
        raise AssertionError("a test tried to run a program")

    monkeypatch.setattr(module.subprocess, "run", never)
    return module


def _sends(daily: ModuleType, summary: Any) -> list[str]:
    sent: list[str] = []
    daily.send_text = lambda body, to: sent.append(body)
    daily._summary = summary
    return sent


COVERS = {"at": NOW.isoformat(), "sessions": {"swing": "2026-12-15"}}


def test_what_was_told_is_remembered_only_once_it_is_sent(daily: ModuleType) -> None:
    """Mutant: write the state before sending. Caught: the night would be lost."""

    def refuse(body: str, to: str) -> None:
        raise subprocess.CalledProcessError(1, ["osascript", to], stderr="not authorised")

    _sends(daily, lambda problems: ("hello", COVERS))
    daily.send_text = refuse
    daily.text_owner()
    assert not daily.TEXT_STATE.exists()

    sent = _sends(daily, lambda problems: ("hello", COVERS))
    daily.text_owner()
    assert sent == ["hello"]
    assert json.loads(daily.TEXT_STATE.read_text()) == COVERS


def test_the_recipient_never_reaches_the_log(
    daily: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mutant: print the exception. Caught: it repeats the whole command."""
    _sends(daily, lambda problems: ("hello", COVERS))
    for failure in (
        subprocess.CalledProcessError(1, ["osascript", "owner@example.com"], stderr="refused"),
        subprocess.TimeoutExpired(["osascript", "owner@example.com"], 1),
        OSError("owner@example.com"),
    ):

        def fail(body: str, to: str, failure: Exception = failure) -> None:
            raise failure

        daily.send_text = fail
        daily.text_owner()
    out, err = capsys.readouterr()
    assert err.count("text not sent") == 3
    assert "owner@example.com" not in out + err


def test_a_summary_that_cannot_be_made_is_itself_texted(daily: ModuleType) -> None:
    def broken(problems: list[str]) -> None:
        raise RuntimeError("no such column")

    sent = _sends(daily, broken)
    daily.text_owner()
    assert len(sent) == 1
    assert "could not be written" in sent[0]
    assert not daily.TEXT_STATE.exists()


def test_a_crash_in_the_night_is_texted_and_still_fails_the_job(daily: ModuleType) -> None:
    def crash(argv: list[str]) -> int:
        raise RuntimeError("disk full")

    told: list[list[str]] = []
    _sends(daily, lambda problems: (told.append(problems) or "x", COVERS))
    daily.main = crash
    assert daily.run([]) == 1
    assert told == [["The nightly run stopped before it finished."]]


def test_the_exit_code_is_the_captures_whatever_becomes_of_the_text(daily: ModuleType) -> None:
    def fail(body: str, to: str) -> None:
        raise OSError

    _sends(daily, lambda problems: ("x", COVERS))
    daily.send_text = fail
    for code in (0, 2):
        daily.main = lambda argv, code=code: code
        assert daily.run([]) == code


def test_a_dry_run_sends_nothing(daily: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    sent = _sends(daily, lambda problems: ("hello", COVERS))
    daily.main = lambda argv: 0
    daily.run(["--dry-run"])
    assert sent == []
    assert "hello" in capsys.readouterr().out
    assert not daily.TEXT_STATE.exists()


def test_with_nobody_to_text_nothing_is_attempted(
    daily: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(daily.TEXT_TO)
    sent = _sends(daily, lambda problems: ("hello", COVERS))
    daily.text_owner()
    assert sent == []


def test_a_missing_backup_is_a_problem(daily: ModuleType) -> None:
    (daily.BACKUPS / "forward-now.sqlite").unlink()
    assert daily._problems(0, False) == ["The nightly copy of the price record was not made."]


def test_the_message_is_an_argument_and_never_part_of_the_script(
    daily: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A quote in a company's name must not be able to end the script."""
    ran: list[list[str]] = []
    monkeypatch.setattr(daily.subprocess, "run", lambda args, **_: ran.append(args))
    body = 'MACY"S" & (do shell script "x")'
    daily.send_text(body, "owner@example.com")
    assert ran[0][-1] == body
    assert body not in ran[0][2]
