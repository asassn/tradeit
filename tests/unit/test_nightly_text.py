"""The nightly text: what it says, when it stays quiet, and what it cannot break.

Nothing here can message anybody: every test of the job replaces
`send_notification`. Sending itself is `test_webpush.py`.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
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
    return f"{text.title}\n\n{text.body}"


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
    assert body.startswith("Something went wrong with TradeIt\n\nSwing portfolio was not updated")
    assert "Swing portfolio was not updated: it is 1 trading day behind, at Mon 14 Dec." in body
    assert "to $100,000" not in body, "an old close must not be told again as tonight's"


def test_a_run_before_the_close_does_not_call_today_missing() -> None:
    midday = dt.datetime(2026, 12, 16, 17, 0, tzinfo=dt.UTC)
    told = LastText(at=NOW, sessions={"swing": DAYS[-1]})
    assert compose([portfolio()], {}, last=told, now=midday) is None


def test_a_problem_is_told_even_when_nothing_else_is_new() -> None:
    told = LastText(at=NOW, sessions={"swing": DAYS[-1]})
    body = said(portfolio(), last=told, problems=["The price download did not finish cleanly."])
    assert body == (
        "Something went wrong with TradeIt\n\nThe price download did not finish cleanly."
    )


def test_companies_the_sec_did_not_answer_for_are_a_problem() -> None:
    body = said(portfolio(announcements={"items": [], "unchecked": ["CNA"]}))
    assert "The SEC has not answered for two days about CNA." in body


# --- the job -----------------------------------------------------------------


@pytest.fixture
def daily(tmp_path: Path) -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "ops" / "forward_daily.py"
    spec = importlib.util.spec_from_file_location("forward_daily_notify_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.BACKUPS = tmp_path
    module.NOTIFIED = tmp_path / "nightly_notification.json"
    module.PHONES = tmp_path / "phones.json"
    module.PHONES.write_text("{}")
    (tmp_path / "forward-now.sqlite").write_bytes(b"")

    def never(*_: object) -> int:
        raise AssertionError("a test tried to send a notification")

    module.send_notification = never
    return module


def _sends(daily: ModuleType, summary: Any, accepted: int = 1) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []

    def send(title: str, body: str) -> int:
        sent.append((title, body))
        return accepted

    daily.send_notification = send
    daily._summary = summary
    return sent


COVERS = {"at": NOW.isoformat(), "sessions": {"swing": "2026-12-15"}}
HELLO = (("TradeIt", "hello"), COVERS)


def test_what_was_told_is_remembered_only_once_a_phone_accepts_it(daily: ModuleType) -> None:
    """Mutant: write the state before sending. Caught: the night would be lost."""
    _sends(daily, lambda problems: HELLO, accepted=0)
    daily.notify_owner()
    assert not daily.NOTIFIED.exists()

    sent = _sends(daily, lambda problems: HELLO)
    daily.notify_owner()
    assert sent == [("TradeIt", "hello")]
    assert json.loads(daily.NOTIFIED.read_text()) == COVERS


def test_a_phones_address_never_reaches_the_log(
    daily: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mutant: print the exception. Caught: it can name the address."""
    _sends(daily, lambda problems: HELLO)

    def fail(title: str, body: str) -> int:
        raise OSError("https://fcm.googleapis.com/fcm/send/secret")

    daily.send_notification = fail
    daily.notify_owner()
    out, err = capsys.readouterr()
    assert "notification not sent: OSError" in err
    assert "secret" not in out + err


def test_a_summary_that_cannot_be_made_is_itself_told(daily: ModuleType) -> None:
    def broken(problems: list[str]) -> None:
        raise RuntimeError("no such column")

    sent = _sends(daily, broken)
    daily.notify_owner()
    assert len(sent) == 1
    assert sent[0][0] == "Something went wrong with TradeIt"
    assert "could not be written" in sent[0][1]
    assert not daily.NOTIFIED.exists()


def test_a_crash_in_the_night_is_told_and_still_fails_the_job(daily: ModuleType) -> None:
    def crash(argv: list[str]) -> int:
        raise RuntimeError("disk full")

    told: list[list[str]] = []
    _sends(daily, lambda problems: (told.append(problems), HELLO)[1])
    daily.main = crash
    assert daily.run([]) == 1
    assert told == [["The nightly run stopped before it finished."]]


def test_the_exit_code_is_the_captures_whatever_becomes_of_the_notification(
    daily: ModuleType,
) -> None:
    def fail(title: str, body: str) -> int:
        raise OSError

    _sends(daily, lambda problems: HELLO)
    daily.send_notification = fail
    for code in (0, 2):
        daily.main = lambda argv, code=code: code
        assert daily.run([]) == code


def test_a_dry_run_sends_nothing(daily: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    sent = _sends(daily, lambda problems: HELLO)
    daily.main = lambda argv: 0
    daily.run(["--dry-run"])
    assert sent == []
    assert "hello" in capsys.readouterr().out
    assert not daily.NOTIFIED.exists()


def test_with_no_phone_to_tell_nothing_is_attempted(daily: ModuleType) -> None:
    daily.PHONES.unlink()
    sent = _sends(daily, lambda problems: HELLO)
    daily.notify_owner()
    assert sent == []


def test_a_missing_backup_is_a_problem(daily: ModuleType) -> None:
    (daily.BACKUPS / "forward-now.sqlite").unlink()
    assert daily._problems(0, False) == ["The nightly copy of the price record was not made."]


def test_one_is_kept_for_its_page_only_once_a_phone_accepts_it(
    daily: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutant: keep it before sending. Caught: the page would list one nobody got."""
    from tradeit import webpush

    spec = importlib.util.spec_from_file_location("forward_daily_fresh", daily.__file__)
    assert spec is not None and spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    fresh.PHONES = daily.PHONES
    opened: list[str | None] = []
    accepted = 0

    def told(*_: object, opens: str | None = None, **__: object) -> webpush.Delivery:
        opened.append(opens)
        return webpush.Delivery(accepted, 0, ())

    monkeypatch.setattr(webpush, "notify", told)
    fresh.send_notification("TradeIt", "hello")
    assert webpush.SentLog(daily.PHONES).newest(9) == ([], 0)
    accepted = 1
    fresh.send_notification("TradeIt", "hello")
    kept, _ = webpush.SentLog(daily.PHONES).newest(9)
    assert [(k["id"], k["body"]) for k in kept] == [(opened[-1], "hello")]
