"""Session data for a paper book that runs forward: the corpus, then the record.

A paper session reads its bars from :class:`~tradeit.backtesting.corpus.
CorpusSessionData`, and ``research-01`` stops on 2026-09-04. The nightly capture
has written bars since 2026-10-14 — into a different file and a different
table, ``ohlcv_bars`` in ``forward.sqlite``. Between them sat a five-week hole,
and a 200-session moving average computed across a hole is a different number
from the one computed across the sessions that actually traded.

So this splices three sources, in order, and **refuses a security wherever the
splice cannot be shown to be one series**:

1. ``research-01`` up to its last session, read exactly as every backtest reads
   it — splits, contradicted prints and point-in-time revisions included;
2. a **backfill** record, fetched once by the same capture with the same vendor
   per security, covering the hole and **overlapping the corpus**, so the join
   is measured rather than assumed;
3. the **forward record**, captured on the evening of each session. Where it and
   the backfill both hold a session, the forward record's bar is used: it is the
   one that was known at the time.

The backfill is a separate file on purpose. The forward record's claim is that
every bar in it was captured on the day; putting bars fetched weeks later into
it would make that claim false for everything that reads it.

Refused, and named, rather than served
--------------------------------------

Each refusal is because serving the security would hand the signal a series
nobody can vouch for. Measured 2026-11-28 over the 195 captured names, the
seams agree to the cent on all but two — ROYL, a sub-cent quote rounded
differently, and ACH, a delisting:

* **a seam that disagrees** — any close more than :data:`SEAM_TOLERANCE` apart
  between two sources on the same session;
* **a seam with no overlap** — nothing to compare, so the join is an assumption;
* **a session missing** after the corpus ends — the moving average would be
  computed across it;
* **two vendors** for one security — their adjustment bases differ (Tiingo
  raw, EODHD ``UNKNOWN``), and mixing them is `RESEARCH_01_DATA_DICTIONARY`
  §0.1a reintroduced by the back door;
* **an unexplained discontinuity** after the corpus ends — a move of at least
  :data:`~tradeit.forward.discontinuity.DISCONTINUITY_RATIO` between sessions.
  The record holds no corporate actions, so an unrecorded split looks exactly
  like this, and a split served as a price crash fires every stop on it.

A **session missing for every security** is not a refusal of one name; it is a
hole in the record, and it raises.

What this does not catch
------------------------

A split smaller than the discontinuity threshold — a 3-for-2 moves the price
by 1.5x, which the threshold, derived from the largest trading move in the
record (1.49x), does not reach. No split fact exists in the forward record to
catch it with. This is `CLAUDE.md` limitation (3) carried forward, not new.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from tradeit.backtesting.corpus import CandidateSource, CorpusSessionData, SessionBars
from tradeit.core.enums import Bartimeframe, KnowledgeTimeSource
from tradeit.core.models import OhlcvBar
from tradeit.forward.discontinuity import DISCONTINUITY_RATIO, find_discontinuities
from tradeit.portfolio.cycle import EntryCandidate

__all__ = ["SEAM_TOLERANCE", "RecordHole", "SplicedSessionData"]

#: The largest relative close difference two sources may show on one session.
#: Measured 2026-11-28: of 3,751 paired closes across both seams the median
#: difference is exactly zero and only two securities exceed half a percent,
#: both sub-dollar. The tolerance separates "the same series" from "not", and
#: no value in the measured distribution sits near it.
SEAM_TOLERANCE = Decimal("0.005")

_CLOSE = dt.time(21, 0)

_RECORD_BARS = text(
    "select instrument_id, session_date, open, high, low, close, volume, source, knowledge_time "
    "from ohlcv_bars where timeframe = '1d' and instrument_id in :ids "
    "and session_date >= :lo and session_date <= :hi"
)
_CALENDAR = text(
    "select session_date from trading_sessions where session_date > :lo and session_date <= :hi "
    "order by session_date"
)


class RecordHole(ValueError):
    """A session after the corpus ends that no record holds for any security."""


Row = tuple[Decimal, Decimal, Decimal, Decimal, Decimal]


@dataclass(frozen=True, slots=True)
class _Close:
    instrument_id: int
    session_date: dt.date
    close: Decimal


def _date(value: object) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])


_Layer = dict[int, dict[dt.date, tuple[Row, str, str]]]


def _read(record: Session, ids: Sequence[int], lo: dt.date, hi: dt.date) -> _Layer:
    """One record's bars, the latest revision per session, with its vendor."""
    out: _Layer = {}
    rows = record.execute(
        _RECORD_BARS.bindparams(bindparam("ids", value=list(ids), expanding=True)),
        {"lo": lo.isoformat(), "hi": hi.isoformat()},
    ).all()
    for instrument_id, day, open_, high, low, close, volume, source, known in rows:
        series = out.setdefault(int(instrument_id), {})
        key = _date(day)
        stamp = str(known)
        held = series.get(key)
        if held is None or stamp >= held[2]:
            o, h, low_, c, v = (Decimal(str(x)) for x in (open_, high, low, close, volume or 0))
            series[key] = ((o, h, low_, c, v), str(source), stamp)
    return out


def _apart(a: Decimal, b: Decimal) -> bool:
    if a <= 0 or b <= 0:
        return True
    return abs(a / b - 1) > SEAM_TOLERANCE


@dataclass(slots=True)
class SplicedSessionData:
    """``SessionData`` over the corpus and then the records, refusing what will not join.

    ``records`` are read in order and a later one wins a session both hold —
    pass the backfill first and the forward record last.
    """

    corpus: Session
    records: tuple[Session, ...]
    universe: tuple[int, ...]
    start: dt.date
    end: dt.date
    candidate_source: CandidateSource
    #: How far before the corpus's last session the records are read, so each
    #: security's join with the corpus can be compared on real sessions.
    overlap_days: int = 30
    refused: dict[int, str] = field(default_factory=dict, init=False)
    corpus_end: dt.date = field(init=False)
    _base: CorpusSessionData = field(init=False)
    _after: dict[dt.date, dict[int, Row]] = field(default_factory=dict, init=False)
    _calendar: list[dt.date] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if not self.records:
            raise ValueError("no record to splice; use CorpusSessionData for the corpus alone")
        self._base = CorpusSessionData(
            session=self.corpus,
            universe=self.universe,
            start=self.start,
            end=self.end,
            candidate_source=self.candidate_source,
        )
        corpus_sessions = list(self._base.sessions(self.start, self.end))
        if not corpus_sessions:
            raise ValueError(f"the corpus holds no session between {self.start} and {self.end}")
        self.corpus_end = corpus_sessions[-1]
        if self.end <= self.corpus_end:
            raise ValueError(
                f"the window ends {self.end}, inside the corpus (to {self.corpus_end}); "
                "there is nothing to splice"
            )
        self._calendar = [
            _date(row[0])
            for row in self.corpus.execute(
                _CALENDAR, {"lo": self.corpus_end.isoformat(), "hi": self.end.isoformat()}
            ).all()
        ]
        self._splice()

    # -- loading -------------------------------------------------------------

    def _splice(self) -> None:
        lo = self.corpus_end - dt.timedelta(days=self.overlap_days)
        layers = [_read(record, self.universe, lo, self.end) for record in self.records]

        held_any = {day for layer in layers for series in layer.values() for day in series}
        holes = [day for day in self._calendar if day not in held_any]
        if holes:
            raise RecordHole(
                f"{len(holes)} session(s) after the corpus ends are in no record for any "
                f"security, first {holes[0]}. A moving average computed across them is not "
                "the one the market traded; capture or backfill them first"
            )

        # Built once: `bars()` constructs a model per security, and asking it
        # per security per day would build the whole universe 195 times over.
        overlap = {day: self._base.bars(day) for day in self._base.sessions(lo, self.corpus_end)}
        for instrument_id in self.universe:
            merged: dict[dt.date, tuple[Row, str]] = {}
            reason: str | None = None
            for layer in layers:
                for day, (row, source, _) in layer.get(instrument_id, {}).items():
                    earlier = merged.get(day)
                    if earlier is not None and reason is None and _apart(earlier[0][3], row[3]):
                        reason = f"two records disagree on {day}: {earlier[0][3]} and {row[3]}"
                    merged[day] = (row, source)
            if reason is None:
                vendors = sorted({source for _, source in merged.values()})
                if len(vendors) > 1:
                    reason = f"served by {', '.join(vendors)}, whose adjustment bases differ"
            if reason is None:
                paired = 0
                for day, corpus_bars in overlap.items():
                    corpus_bar = corpus_bars.get(instrument_id)
                    ours = merged.get(day)
                    if corpus_bar is None or ours is None:
                        continue
                    paired += 1
                    if _apart(corpus_bar.close, ours[0][3]):
                        reason = (
                            f"the record and the corpus disagree on {day}: "
                            f"{ours[0][3]} against {corpus_bar.close}"
                        )
                        break
                if reason is None and paired == 0:
                    reason = (
                        "no session where the record overlaps the corpus, so the join is unmeasured"
                    )
            if reason is None:
                missing = [day for day in self._calendar if day not in merged]
                if missing:
                    reason = (
                        f"no bar on {len(missing)} session(s) after the corpus ends, first "
                        f"{missing[0]}"
                    )
            if reason is None:
                last = self._last_corpus_close(instrument_id)
                closes = [
                    _Close(instrument_id, day, row[3])
                    for day, (row, _) in merged.items()
                    if day > self.corpus_end
                ]
                if last is not None:
                    closes.append(last)
                found = find_discontinuities(closes, ratio=DISCONTINUITY_RATIO)
                if found:
                    hit = found[0]
                    reason = (
                        f"an unexplained {hit.ratio.quantize(Decimal('0.01'))}x move from "
                        f"{hit.previous_session} to {hit.session}; the record holds no "
                        "corporate action, so an unrecorded split looks exactly like this"
                    )
            if reason is not None:
                self.refused[instrument_id] = reason
                continue
            for day in self._calendar:
                self._after.setdefault(day, {})[instrument_id] = merged[day][0]

    def _last_corpus_close(self, instrument_id: int) -> _Close | None:
        for day in reversed(list(self._base.sessions(self.start, self.corpus_end))):
            bar = self._base.bars(day).get(instrument_id)
            if bar is not None:
                return _Close(instrument_id, day, bar.close)
        return None

    # -- SessionData ---------------------------------------------------------

    def sessions(self, start: dt.date, end: dt.date) -> Sequence[dt.date]:
        days = [*self._base.sessions(self.start, self.corpus_end), *self._calendar]
        return [day for day in days if start <= day <= end]

    def bars(self, session_date: dt.date) -> SessionBars:
        if session_date <= self.corpus_end:
            return {
                i: bar for i, bar in self._base.bars(session_date).items() if i not in self.refused
            }
        stamp = dt.datetime.combine(session_date, _CLOSE, tzinfo=dt.UTC)
        return {
            instrument_id: OhlcvBar(
                instrument_id=instrument_id,
                timeframe=Bartimeframe.D1,
                session_date=session_date,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
                event_time=stamp,
                knowledge_time=stamp,
                knowledge_source=KnowledgeTimeSource.VENDOR_INGEST,
            )
            for instrument_id, (open_, high, low, close, volume) in self._after.get(
                session_date, {}
            ).items()
        }

    def candidates(self, session_date: dt.date) -> Sequence[EntryCandidate]:
        return self.candidate_source(session_date, self.bars(session_date))

    def splits_on(self, session_date: dt.date) -> Mapping[int, Decimal]:
        if session_date > self.corpus_end:
            # The record holds no corporate actions. A split large enough to
            # matter refuses its security above; see the module docstring.
            return {}
        return {
            i: ratio
            for i, ratio in self._base.splits_on(session_date).items()
            if i not in self.refused
        }

    @property
    def bar_count(self) -> int:
        return sum(len(self.bars(day)) for day in self.sessions(self.start, self.end))

    @property
    def last_session(self) -> dt.date:
        return self._calendar[-1] if self._calendar else self.corpus_end
