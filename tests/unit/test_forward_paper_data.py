"""The corpus, then the records, spliced only where the join can be measured.

Synthetic corpus and records, built with the same tables the real files use.
Each refusal is pinned separately, because each guards a different way a
spliced series can look continuous and not be one.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tests.unit.test_decide_runner import _bars, _listed, _weekdays
from tradeit.forward.paper_data import RecordHole, SplicedSessionData
from tradeit.storage.tables import Base, OhlcvBar

START = dt.date(2026, 6, 1)
CORPUS_END = dt.date(2026, 9, 4)
END = dt.date(2026, 9, 18)
OVERLAP = [d for d in _weekdays(dt.date(2026, 8, 24), CORPUS_END)]
AFTER = _weekdays(dt.date(2026, 9, 7), END)


def _calendar(corpus: Session, days: list[dt.date]) -> None:
    corpus.execute(text("create table if not exists trading_sessions (session_date date)"))
    for day in days:
        corpus.execute(text("insert into trading_sessions values (:d)"), {"d": day.isoformat()})
    corpus.flush()


def _record(path: Path) -> Session:
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _put(
    record: Session,
    sid: int,
    days: list[dt.date],
    close: str = "100",
    source: str = "eodhd",
    known: dt.datetime | None = None,
) -> None:
    for day in days:
        stamp = known or dt.datetime.combine(day + dt.timedelta(days=1), dt.time(3), tzinfo=dt.UTC)
        record.add(
            OhlcvBar(
                instrument_id=sid,
                timeframe="1d",
                session_date=day,
                event_time=dt.datetime.combine(day, dt.time(21), tzinfo=dt.UTC),
                knowledge_time=stamp,
                knowledge_source="vendor_ingest",
                open=Decimal(close),
                high=Decimal(close),
                low=Decimal(close),
                close=Decimal(close),
                volume=Decimal(1_000_000),
                quality="ok",
                source=source,
            )
        )
    record.commit()


@pytest.fixture
def corpus(db_session: Session) -> dict[str, int]:
    """Two names priced 100 through the corpus end, and a calendar beyond it."""
    days = _weekdays(START, CORPUS_END)
    ids = {}
    for ticker in ("AAA", "BBB"):
        sid = _listed(db_session, ticker)
        _bars(db_session, sid, days, close="100")
        ids[ticker] = sid
    _calendar(db_session, AFTER)
    return ids


def _data(db_session: Session, ids: dict[str, int], *records: Session) -> SplicedSessionData:
    return SplicedSessionData(
        corpus=db_session,
        records=records,
        universe=tuple(sorted(ids.values())),
        start=START,
        end=END,
        candidate_source=lambda day, bars: [],
    )


def _clean(record: Session, sid: int, close: str = "100") -> None:
    _put(record, sid, [*OVERLAP, *AFTER], close=close)


def test_the_record_continues_the_corpus(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    for sid in corpus.values():
        _clean(record, sid)

    data = _data(db_session, corpus, record)

    assert data.refused == {}
    assert data.corpus_end == CORPUS_END
    assert data.sessions(CORPUS_END, END) == [CORPUS_END, *AFTER]
    assert set(data.bars(AFTER[0])) == set(corpus.values())
    assert data.last_session == END


def test_a_seam_that_disagrees_refuses_the_security(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _clean(record, corpus["BBB"], close="101")  # 1% off the corpus at the overlap

    data = _data(db_session, corpus, record)

    assert list(data.refused) == [corpus["BBB"]]
    assert "disagree" in data.refused[corpus["BBB"]]
    assert corpus["BBB"] not in data.bars(AFTER[0])
    assert corpus["BBB"] not in data.bars(CORPUS_END), "refused in the corpus era too"


def test_a_record_with_no_overlap_is_an_unmeasured_join(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _put(record, corpus["BBB"], AFTER)

    data = _data(db_session, corpus, record)

    assert "join is unmeasured" in data.refused[corpus["BBB"]]


def test_a_missing_session_refuses_the_security(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _put(record, corpus["BBB"], [*OVERLAP, *AFTER[:3], *AFTER[4:]])

    data = _data(db_session, corpus, record)

    assert f"first {AFTER[3]}" in data.refused[corpus["BBB"]]


def test_a_session_no_record_holds_is_a_hole_not_a_refusal(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    for sid in corpus.values():
        _put(record, sid, [*OVERLAP, *AFTER[:5], *AFTER[6:]])

    with pytest.raises(RecordHole, match=f"first {AFTER[5]}"):
        _data(db_session, corpus, record)


def test_two_vendors_for_one_security_are_refused(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _put(record, corpus["BBB"], OVERLAP, source="tiingo")
    _put(record, corpus["BBB"], AFTER, source="eodhd")

    data = _data(db_session, corpus, record)

    assert "adjustment bases differ" in data.refused[corpus["BBB"]]


def test_an_unrecorded_split_after_the_corpus_is_refused(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _put(record, corpus["BBB"], [*OVERLAP, *AFTER[:4]])
    _put(record, corpus["BBB"], AFTER[4:], close="50")

    data = _data(db_session, corpus, record)

    assert "2.00x move" in data.refused[corpus["BBB"]]


def test_a_split_at_the_seam_itself_is_caught(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    """The corpus's last close anchors the scan, so the first record bar counts."""
    record = _record(tmp_path / "f.sqlite")
    _clean(record, corpus["AAA"])
    _put(record, corpus["BBB"], OVERLAP)
    _put(record, corpus["BBB"], AFTER, close="40")

    data = _data(db_session, corpus, record)

    assert f"from {CORPUS_END} to {AFTER[0]}" in data.refused[corpus["BBB"]]


def test_the_later_record_wins_a_shared_session(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    backfill, forward = _record(tmp_path / "b.sqlite"), _record(tmp_path / "f.sqlite")
    for sid in corpus.values():
        _clean(backfill, sid)
        _put(forward, sid, AFTER[2:], close="100.2")  # within tolerance

    data = _data(db_session, corpus, backfill, forward)

    assert data.refused == {}
    assert data.bars(AFTER[1])[corpus["AAA"]].close == Decimal(100)
    assert data.bars(AFTER[2])[corpus["AAA"]].close == Decimal("100.2")


def test_two_records_that_disagree_refuse_the_security(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    backfill, forward = _record(tmp_path / "b.sqlite"), _record(tmp_path / "f.sqlite")
    for sid in corpus.values():
        _clean(backfill, sid)
    _put(forward, corpus["BBB"], AFTER[2:], close="103")

    data = _data(db_session, corpus, backfill, forward)

    assert "two records disagree" in data.refused[corpus["BBB"]]
    assert corpus["AAA"] not in data.refused


def test_the_latest_revision_in_a_record_is_the_one_served(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    record = _record(tmp_path / "f.sqlite")
    for sid in corpus.values():
        _clean(record, sid)
    late = dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
    _put(record, corpus["AAA"], [AFTER[0]], close="100.3", known=late)

    data = _data(db_session, corpus, record)

    assert data.bars(AFTER[0])[corpus["AAA"]].close == Decimal("100.3")


def test_a_window_inside_the_corpus_has_nothing_to_splice(
    db_session: Session, corpus: dict[str, int], tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="nothing to splice"):
        SplicedSessionData(
            corpus=db_session,
            records=(_record(tmp_path / "f.sqlite"),),
            universe=tuple(corpus.values()),
            start=START,
            end=CORPUS_END,
            candidate_source=lambda day, bars: [],
        )
