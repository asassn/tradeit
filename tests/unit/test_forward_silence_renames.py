"""A silence closed by a rename a person already recorded, and only that.

Shaped on MGPI -> CASK: effective 2026-11-02, the vendor served MGPI until
2026-11-10, CASK prints after. Before this, MGPI headed the nightly silence
report for weeks after the rename was approved. Every test but the first is a
way a rename could close a silence it does not explain -- which would remove a
real delisting from the record built to keep them.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy.orm import Session

from tradeit import cli_forward
from tradeit.cli_forward import _recorded_renames
from tradeit.forward.renames import TickerChange, TickerChangeRefused
from tradeit.forward.silence import RECORDED_RENAME_DAYS, explained_by_renames
from tradeit.storage.tables import Issuer, IssuerIdentifier, Security, SymbolAlias

EFFECTIVE = dt.date(2026, 11, 2)
STOP = dt.date(2026, 11, 10)
RENAME = [("MGPI", "CASK", EFFECTIVE)]
PRINTING = {"MGPI": STOP, "CASK": dt.date(2026, 12, 7)}


def test_the_recorded_rename_closes_its_own_silence() -> None:
    closed = explained_by_renames({"MGPI": STOP}, RENAME, PRINTING)

    assert list(closed) == ["MGPI"]
    assert closed["MGPI"].new_ticker == "CASK"
    assert "Closed, not a delisting" in closed["MGPI"].describe()


def test_another_silent_symbol_is_left_open() -> None:
    assert explained_by_renames({"ELME": STOP}, RENAME, PRINTING) == {}


@pytest.mark.parametrize("offset", [RECORDED_RENAME_DAYS + 1, -(RECORDED_RENAME_DAYS + 1)])
def test_a_stop_far_from_the_rename_is_a_different_event(offset: int) -> None:
    """Mutant: drop the window, or make it one-sided. Each sign catches one."""
    stop = EFFECTIVE + dt.timedelta(days=offset)
    prints = {"MGPI": stop, "CASK": stop + dt.timedelta(days=30)}

    assert explained_by_renames({"MGPI": stop}, RENAME, prints) == {}


def test_the_edge_of_the_window_still_closes() -> None:
    """Mutant: `>=` for `>`. Caught."""
    stop = EFFECTIVE + dt.timedelta(days=RECORDED_RENAME_DAYS)
    prints = {"MGPI": stop, "CASK": stop}

    assert list(explained_by_renames({"MGPI": stop}, RENAME, prints)) == ["MGPI"]


@pytest.mark.parametrize(
    "cask",
    [None, STOP - dt.timedelta(days=1)],
    ids=["new ticker never printed", "new ticker stopped before the old one"],
)
def test_a_new_ticker_nobody_has_seen_trade_closes_nothing(cask: dt.date | None) -> None:
    """Mutant: drop the resumed check. Caught by both cases."""
    prints = {"MGPI": STOP, "CASK": cask}

    assert explained_by_renames({"MGPI": STOP}, RENAME, prints) == {}


def test_a_symbol_that_never_printed_is_not_closed() -> None:
    assert explained_by_renames({"MGPI": None}, RENAME, PRINTING) == {}


NOW = dt.datetime(2026, 8, 14, tzinfo=dt.UTC)


def _security(session: Session, cik: str, ticker: str) -> int:
    issuer = Issuer(display_name=f"CIK {cik}", source="test")
    session.add(issuer)
    session.flush()
    session.add(
        IssuerIdentifier(
            issuer_id=issuer.issuer_id,
            namespace="sec_cik",
            value=cik,
            value_normalized=str(int(cik)),
            role="primary",
            citation="test",
            source="test",
        )
    )
    security = Security(issuer_id=issuer.issuer_id, security_type="common_stock", source="test")
    session.add(security)
    session.flush()
    session.add(
        SymbolAlias(
            security_id=security.security_id,
            alias_kind="ticker",
            alias_value=ticker,
            valid_from=dt.date(1990, 1, 1),
            valid_to=None,
            knowledge_time=NOW,
            knowledge_source="sec_company_tickers",
            citation="snapshot",
            source="test",
        )
    )
    session.flush()
    return int(security.security_id)


def _change(sid: int, cik: str) -> TickerChange:
    return TickerChange(
        cik=cik,
        security_id=sid,
        old_ticker="MGPI",
        new_ticker="CASK",
        effective=EFFECTIVE,
        accession="0000835011-26-000124",
        quote="from “MGPI” to “CASK”",
    )


def test_the_report_uses_only_renames_the_corpus_admits(db_session: Session) -> None:
    sid = _security(db_session, "835011", "MGPI")

    admitted, notes = _recorded_renames(db_session, [_change(sid, "835011")])

    assert admitted == RENAME
    assert notes == []


def test_a_rename_the_book_would_refuse_closes_no_silence(db_session: Session) -> None:
    """The report must not close a silence on a rename the paper book refuses.

    Mutant: pass every loaded change through without `admitted_renames`. Caught.
    """
    sid = _security(db_session, "835011", "MGPI")

    admitted, notes = _recorded_renames(db_session, [_change(sid, "999999")])

    assert admitted == []
    assert len(notes) == 1 and "someone else's" in notes[0]


def test_an_unreadable_evidence_file_closes_nothing_and_says_so(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed: every silence then reaches the classifier as before.

    Mutant: let the exception escape. Caught -- and the nightly job would lose
    the whole silence report over one bad entry.
    """

    def broken() -> tuple[TickerChange, ...]:
        raise TickerChangeRefused("MGPI -> CASK: no recorded approval")

    monkeypatch.setattr(cli_forward, "load_changes", broken)

    admitted, notes = _recorded_renames(db_session)

    assert admitted == []
    assert "not read" in notes[0]
