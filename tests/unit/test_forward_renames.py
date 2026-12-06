"""Ticker changes after the corpus ends, from the registrant's own filing.

Synthetic, shaped on MGPI -> CASK. Each refusal is a way a rename could splice
two companies. The corpus itself is never written: the first version of this
wrote the rename into ``symbol_aliases`` and left the security with an empty
adjudicated window -- see ``tradeit.forward.renames``.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradeit.decide import resolve_universe
from tradeit.forward.renames import (
    EVIDENCE,
    TickerChange,
    TickerChangeRefused,
    admitted_renames,
    load_changes,
)
from tradeit.research01.series import adjudicated_window
from tradeit.storage.tables import Issuer, IssuerIdentifier, Security, SymbolAlias

NOW = dt.datetime(2026, 8, 14, tzinfo=dt.UTC)
EFFECTIVE = dt.date(2026, 11, 2)
QUOTE = "its Nasdaq ticker symbol will also change from “MGPI” to “CASK”"


def _security(session: Session, cik: str, ticker: str | None = None) -> int:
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
    if ticker:
        _alias(session, int(security.security_id), ticker, dt.date(1990, 1, 1), None)
    return int(security.security_id)


def _alias(session: Session, sid: int, ticker: str, start: dt.date, end: dt.date | None) -> None:
    session.add(
        SymbolAlias(
            security_id=sid,
            alias_kind="ticker",
            alias_value=ticker,
            valid_from=start,
            valid_to=end,
            knowledge_time=NOW,
            knowledge_source="sec_company_tickers",
            citation="snapshot",
            source="test",
        )
    )
    session.flush()


def _change(sid: int, cik: str = "835011") -> TickerChange:
    return TickerChange(
        cik=cik,
        security_id=sid,
        old_ticker="MGPI",
        new_ticker="CASK",
        effective=EFFECTIVE,
        accession="0000835011-26-000124",
        quote=QUOTE,
    )


def test_the_new_ticker_means_the_same_security_from_the_effective_date(
    db_session: Session,
) -> None:
    sid = _security(db_session, "835011", "MGPI")
    renames, refused = admitted_renames(db_session, [_change(sid)])
    assert refused == {}

    before = resolve_universe(
        db_session, ("CASK",), EFFECTIVE - dt.timedelta(days=1), extra=renames
    )
    assert before[0] == {}
    assert resolve_universe(db_session, ("CASK",), EFFECTIVE, extra=renames)[0] == {"CASK": sid}


def test_the_corpus_is_not_written_and_its_window_is_unchanged(db_session: Session) -> None:
    sid = _security(db_session, "835011", "MGPI")
    window = adjudicated_window(db_session, sid)

    admitted_renames(db_session, [_change(sid)])

    assert db_session.scalar(select(func.count()).select_from(SymbolAlias)) == 1
    assert adjudicated_window(db_session, sid) == window


def test_a_filing_from_another_registrant_is_refused(db_session: Session) -> None:
    sid = _security(db_session, "835011", "MGPI")

    renames, refused = admitted_renames(db_session, [_change(sid, cik="999999")])

    assert renames == ()
    assert "someone else's" in refused["MGPI->CASK"]


def test_an_old_ticker_that_meant_another_security_is_refused(db_session: Session) -> None:
    sid = _security(db_session, "835011")
    _security(db_session, "123456", "MGPI")

    renames, refused = admitted_renames(db_session, [_change(sid)])

    assert renames == ()
    assert "did not mean security" in refused["MGPI->CASK"]


def test_a_new_ticker_another_security_holds_is_refused(db_session: Session) -> None:
    sid = _security(db_session, "835011", "MGPI")
    _security(db_session, "123456", "CASK")

    renames, refused = admitted_renames(db_session, [_change(sid)])

    assert renames == ()
    assert "ambiguous" in refused["MGPI->CASK"]


def test_a_new_ticker_another_security_gave_up_long_ago_is_reuse(db_session: Session) -> None:
    sid = _security(db_session, "835011", "MGPI")
    other = _security(db_session, "123456")
    _alias(db_session, other, "CASK", dt.date(2001, 1, 1), dt.date(2005, 1, 1))

    renames, refused = admitted_renames(db_session, [_change(sid)])

    assert refused == {}
    assert [a.ticker for a in renames] == ["CASK"]


def test_the_resolver_still_refuses_a_rename_onto_a_held_ticker(db_session: Session) -> None:
    # Belt to the refusal above: even an unchecked rename cannot outvote the corpus.
    sid = _security(db_session, "835011", "MGPI")
    _security(db_session, "123456", "CASK")

    resolved, unresolved = resolve_universe(
        db_session, ("CASK",), EFFECTIVE, extra=[_change(sid).alias()]
    )

    assert resolved == {}
    assert "2 securities" in unresolved["CASK"]


def test_a_rename_naming_what_the_corpus_already_says_is_one_claim(db_session: Session) -> None:
    sid = _security(db_session, "835011", "CASK")

    resolved, _ = resolve_universe(db_session, ("CASK",), EFFECTIVE, extra=[_change(sid).alias()])

    assert resolved == {"CASK": sid}


def test_the_recorded_evidence_loads() -> None:
    changes = load_changes(EVIDENCE)

    assert [(c.old_ticker, c.new_ticker, c.security_id, c.effective) for c in changes] == [
        ("MGPI", "CASK", 2955, EFFECTIVE)
    ]


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [("approved", "", "approval"), ("quote", "the symbol changed", "name both")],
)
def test_an_entry_not_fit_to_use_does_not_load(
    tmp_path: Path, field: str, value: str, match: str
) -> None:
    raw = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    raw["changes"][0][field] = value
    path = tmp_path / "changes.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(TickerChangeRefused, match=match):
        load_changes(path)


def test_the_dashboard_labels_the_security_by_its_new_ticker_from_the_change(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tradeit.api import paper_route

    sid = _security(db_session, "835011", "MGPI")
    monkeypatch.setattr(paper_route, "load_changes", lambda: (_change(sid),))

    before = EFFECTIVE - dt.timedelta(days=1)
    assert paper_route.tickers_on(db_session, [sid], before) == {sid: "MGPI"}
    assert paper_route.tickers_on(db_session, [sid], EFFECTIVE) == {sid: "CASK"}


def test_a_refused_rename_leaves_the_dashboard_on_the_corpus_name(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tradeit.api import paper_route

    sid = _security(db_session, "835011", "MGPI")
    monkeypatch.setattr(paper_route, "load_changes", lambda: (_change(sid, cik="999999"),))

    assert paper_route.tickers_on(db_session, [sid], EFFECTIVE) == {sid: "MGPI"}
