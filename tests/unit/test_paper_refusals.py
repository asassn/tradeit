"""What the paper book turned down, recorded beside what it did.

A page of purchases alone looks the same whether the limits work or not. The
driver now reports every candidate it declined and the stage that declined it
-- ranker, risk, sizing, or rounding to zero shares -- and one decision per
session whatever it declined, so "refused nothing" can be told from "never
recorded". These pin each stage, through the real driver.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from tests.unit.test_paper_session_resume import (
    CONFIG,
    DAYS,
    _bar,
    _candidate,
    _driver,
    _portfolio,
    _restart,
    _run_until_held,
    _venue,
)
from tradeit.api import create_app
from tradeit.core.enums import RiskDecision, RiskLimitType
from tradeit.execution.journal import JournalEntryKind
from tradeit.execution.live_shape import LiveShapedSession
from tradeit.observability.portfolio_record import record_decision, record_portfolio_snapshot
from tradeit.portfolio.allocation import DiversityAwareRanker
from tradeit.portfolio.base import PortfolioState, RankerRefusal, SizingDecision
from tradeit.portfolio.cycle import CyclePlan, EntryCandidate, PlannedEntry, PortfolioCycle
from tradeit.portfolio.sizing import RiskBasedSizer
from tradeit.portfolio.stops import StopContext, StopLadder
from tradeit.risk.base import RiskAssessment, RiskVerdict
from tradeit.risk.engine import MostRestrictiveEngine
from tradeit.storage.tables import Base, JournalEntry


@dataclass(frozen=True)
class _Wall:
    """A rule that refuses everything, so the risk stage is exercised for real."""

    @property
    def name(self) -> str:
        return "test_wall"

    @property
    def limit_type(self) -> RiskLimitType:
        return RiskLimitType.MAX_POSITIONS

    @property
    def parameters(self) -> dict[str, object]:
        return {}

    def evaluate(self, proposal: SizingDecision, portfolio: PortfolioState) -> RiskAssessment:
        return RiskAssessment(
            rule_name=self.name,
            limit_type=self.limit_type,
            decision=RiskDecision.REJECT,
            reason="nothing passes",
        )


def _walled(db_session: Session) -> LiveShapedSession:
    driver = _driver(db_session, _venue())
    driver.cycle = PortfolioCycle(
        sizer=RiskBasedSizer(
            sizing=CONFIG.sizing, risk=CONFIG.risk, max_participation=Decimal("0.02")
        ),
        engine=MostRestrictiveEngine(rule_set=(_Wall(),), sizing=CONFIG.sizing),
        ranker=DiversityAwareRanker(
            correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
        ),
        ladder=StopLadder(config=CONFIG.exits),
    )
    return driver


@dataclass
class _Scripted:
    """A cycle that returns a plan the test writes, for the stages no real
    configuration here reaches cheaply: a ranker veto, a sizing rejection, and
    an accepted size under one share."""

    entries: tuple[PlannedEntry, ...] = ()
    refusals: tuple[RankerRefusal, ...] = ()

    def plan(
        self,
        state: PortfolioState,
        candidates: list[EntryCandidate],
        contexts: dict[int, StopContext],
    ) -> CyclePlan:
        return CyclePlan(
            stop_updates=(),
            exits=(),
            entries=self.entries,
            projected=state,
            refusals=self.refusals,
        )


def _planned(
    candidate: EntryCandidate,
    quantity: str,
    *,
    rejected: str | None = None,
    binding: str = "risk",
) -> PlannedEntry:
    sizing = SizingDecision(
        instrument_id=candidate.instrument_id,
        quantity=Decimal(quantity),
        entry_price=candidate.entry_price,
        stop_price=candidate.stop_price,
        risk_per_share=candidate.entry_price - candidate.stop_price,
        risk_amount=Decimal(0),
        risk_fraction=Decimal(0),
        notional=Decimal(0),
        binding_constraint=binding,
        rejected=rejected is not None,
        rejection_reason=rejected,
    )
    verdict = RiskVerdict(
        decision=RiskDecision.ALLOW, assessments=(), final_quantity=Decimal(quantity)
    )
    return PlannedEntry(
        candidate=candidate, sizing=sizing, verdict=verdict, quantity=Decimal(quantity)
    )


def test_a_risk_rejection_is_reported_with_the_rule_that_made_it(db_session: Session) -> None:
    driver = _walled(db_session)
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    decision = driver.last_decision()
    assert decision is not None
    assert (decision.considered, decision.entered) == (1, 0)
    (declined,) = decision.declined
    assert declined.stage == "risk"
    assert declined.reasons == ("test_wall",)
    assert declined.entry_price == Decimal(100)


def test_an_accepted_entry_declines_nothing_and_is_still_a_decision(
    db_session: Session,
) -> None:
    driver = _driver(db_session, _venue())
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    decision = driver.last_decision()
    assert decision is not None
    assert (decision.considered, decision.entered, decision.declined) == (1, 1, ())


def test_a_ranker_veto_is_reported(db_session: Session) -> None:
    driver = _driver(db_session, _venue())
    driver.cycle = _Scripted(  # type: ignore[assignment]
        refusals=(
            RankerRefusal(
                instrument_id=1, reasons=("sector_limit_reached",), ranker="fit", standing=1
            ),
        )
    )
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    (declined,) = driver.last_decision().declined  # type: ignore[union-attr]
    assert (declined.stage, declined.reasons) == ("ranker", ("sector_limit_reached",))
    assert declined.score == 0.5


def test_a_sizing_rejection_is_reported_with_its_reason(db_session: Session) -> None:
    candidate = _candidate(DAYS[0], 100)
    driver = _driver(db_session, _venue())
    driver.cycle = _Scripted(  # type: ignore[assignment]
        entries=(_planned(candidate, "0", rejected="below minimum", binding="min_notional"),)
    )
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [candidate])

    (declined,) = driver.last_decision().declined  # type: ignore[union-attr]
    assert (declined.stage, declined.reasons) == ("sizing", ("min_notional",))


def test_a_size_under_one_share_is_a_refusal_not_a_silence(db_session: Session) -> None:
    """Accepted by sizing and risk, and never placed. It used to vanish."""
    candidate = _candidate(DAYS[0], 100)
    driver = _driver(db_session, _venue())
    driver.cycle = _Scripted(entries=(_planned(candidate, "0.4"),))  # type: ignore[assignment]
    outcome = driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [candidate])

    assert outcome.orders_placed == 0
    (declined,) = driver.last_decision().declined  # type: ignore[union-attr]
    assert (declined.stage, declined.reasons) == ("rounding", ("under_one_share",))


def test_a_halted_session_records_that_it_decided_nothing(db_session: Session) -> None:
    pid = _portfolio(db_session)
    _run_until_held(db_session, pid)
    exposed = _restart(db_session, pid, restore_venue=False)

    exposed.run_session(DAYS[3], {1: _bar(DAYS[3], 121)}, [])

    decision = exposed.last_decision()
    assert decision is not None and decision.undecided is not None
    assert "discrepancies" in decision.undecided


def test_each_session_writes_one_decision_row_and_one_row_per_refusal(
    db_session: Session,
) -> None:
    pid = _portfolio(db_session)
    driver = _walled(db_session)
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    written = record_decision(db_session, pid, driver.last_decision())  # type: ignore[arg-type]
    db_session.flush()

    rows = db_session.execute(select(JournalEntry).order_by(JournalEntry.id)).scalars().all()
    kinds = [r.entry_type for r in rows]
    assert written.declined == 1
    assert kinds.count(str(JournalEntryKind.DECISION)) == 1
    assert kinds.count(str(JournalEntryKind.DECLINED)) == 1
    declined = next(r for r in rows if r.entry_type == str(JournalEntryKind.DECLINED))
    assert declined.instrument_id == 1
    assert declined.context["stage"] == "risk"
    assert declined.context["reasons"] == ["test_wall"]


def _served_book(tmp_path: Path, *, with_decisions: bool) -> dict:
    path = tmp_path / "book.sqlite"
    engine = create_engine(f"sqlite:///{path}", future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, future=True)() as book:
        pid = _portfolio(book)
        driver = _walled(book)
        driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])
        if with_decisions:
            record_decision(book, pid, driver.last_decision())  # type: ignore[arg-type]
        record_portfolio_snapshot(book, driver.state(), session_date=DAYS[0])
        book.commit()
    record = tmp_path / "record.sqlite"
    Base.metadata.create_all(create_engine(f"sqlite:///{record}", future=True))
    app = create_app(f"sqlite:///{record}", None, None, None, f"sqlite:///{path}")
    return TestClient(app).get("/paper").json()["portfolios"][0]


def test_the_screen_shows_the_refusal(tmp_path: Path) -> None:
    book = _served_book(tmp_path, with_decisions=True)

    assert book["refusals_recorded"] is True
    (refused,) = book["refused"]
    assert (refused["stage"], refused["reasons"]) == ("risk", ["test_wall"])
    assert book["decisions"][0]["declined"] == 1


def test_a_book_without_decision_rows_is_not_recorded_rather_than_clean(tmp_path: Path) -> None:
    book = _served_book(tmp_path, with_decisions=False)

    assert book["refusals_recorded"] is False
    assert book["refused"] == []


def test_a_session_that_refused_nothing_still_writes_its_decision(db_session: Session) -> None:
    """The row that tells "refused nothing" from "never recorded".

    Found by a mutant that wrote the decision row only when something was
    declined: every other test here declines something, so it survived.
    """
    pid = _portfolio(db_session)
    driver = _driver(db_session, _venue())
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    record_decision(db_session, pid, driver.last_decision())  # type: ignore[arg-type]
    db_session.flush()

    # The invariant is the decision row with no refusal beside it. Since
    # 2026-11-29 the buy it placed is journalled too, so the session's rows
    # are no longer the decision alone.
    kinds = [r.entry_type for r in db_session.execute(select(JournalEntry)).scalars()]
    assert kinds.count(str(JournalEntryKind.DECISION)) == 1
    assert str(JournalEntryKind.DECLINED) not in kinds


def test_the_sizer_is_not_reported_as_a_risk_rule(db_session: Session) -> None:
    """The engine wraps a sizer refusal as a REJECT named `sizer`; it is sizing.

    Through the real sizer and engine, with the minimum position raised past
    anything the capital can buy -- the shape of 40 of 82 refusals on a
    195-name book over 2012-2014.
    """
    sizing = CONFIG.sizing.model_copy(update={"min_position_notional": 10_000_000.0})
    driver = _driver(db_session, _venue())
    driver.cycle = PortfolioCycle(
        sizer=RiskBasedSizer(sizing=sizing, risk=CONFIG.risk, max_participation=Decimal("0.02")),
        engine=MostRestrictiveEngine(rule_set=(), sizing=sizing),
        ranker=DiversityAwareRanker(
            correlation_weight=0.0, sector_penalty_per_holding=0.0, held_sectors={}
        ),
        ladder=StopLadder(config=CONFIG.exits),
    )
    driver.run_session(DAYS[0], {1: _bar(DAYS[0], 100)}, [_candidate(DAYS[0], 100)])

    (declined,) = driver.last_decision().declined  # type: ignore[union-attr]
    assert declined.stage == "sizing"
    assert "sizer" not in declined.reasons
