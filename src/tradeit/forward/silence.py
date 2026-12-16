"""Why a forward symbol stopped printing — exit, or still alive under a new name?

**The defect this exists to stop.** A security that stops printing is recorded
as silent, and silence is how the forward record observes a delisting. But a
company that *renames and changes ticker* also stops printing under the old
symbol — and recording that as an exit puts a **false delisting** into the one
record built to be survivorship-honest. That is the corpus's own defect,
reproduced forward, where it was supposed to be impossible.

It is not hypothetical. Measured 2026-11-15 on a record 17 sessions old, with
four silent symbols:

====  ====================================================  ==================
sym   what EDGAR says                                       what it means
====  ====================================================  ==================
ELME  ``25-NSE`` 2026-10-26, ``15-12G`` 2026-11-06           a real exit
MGPI  no 25, no 15; filer renamed; ``4`` filed 2026-11-12    **not an exit**
====  ====================================================  ==================

MGPI renamed and kept trading under another ticker.
`FORWARD_EXIT_ADJUDICATION_2026-11-14.md` reached the same conclusion by hand
the day before — *"do not record a survivorship exit for MGPI"* — after a long
document of manual filing reads. This is that reasoning made repeatable.

**Report only. It writes nothing and decides nothing.** A verdict here is a lead
for a person, and the adjudication that settles identity stays manual:
`MANUAL_VERIFIED` means a person read the filing, and
`tradeit.edgar.acquire` says so structurally.

Why it could not be automated before
------------------------------------

Not the algorithm — :mod:`tradeit.edgar.exit_cause` has classified exits from
EDGAR evidence for months. **The local index was three months stale and nothing
said so.** Measured 2026-11-15: 2026 QTR3 had been downloaded mid-quarter and
held filings only to 2026-08-13; QTR4 did not exist. Every forward silence falls
in that hole, so the classifier returned "no exit found" for MGPI — a confident
wrong answer produced by missing data rather than by evidence.

So **index age is checked first and the check fails closed.** If the newest
filing the index holds predates the silence, the verdict is ``UNRESOLVED`` and
the reason says so. *"The index cannot speak to this"* and *"the filings show no
exit"* are different answers and must never be returned as the same one — which
is the whole `UNRESOLVED`-is-first-class discipline, applied to the one place it
had quietly stopped applying.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "EXIT_FORM_PREFIXES",
    "EXIT_WINDOW",
    "RECORDED_RENAME_DAYS",
    "RENAME_WINDOW_DAYS",
    "RenamedSilence",
    "SilenceFinding",
    "SilenceVerdict",
    "classify_silence",
    "explained_by_renames",
    "load_index_filings",
    "quarters_covering",
]

#: Forms that certify a security leaving the public market. ``25`` and
#: ``25-NSE`` notify an exchange delisting; ``15``, ``15-12B``, ``15-12G`` and
#: ``15F-*`` certify deregistration. Matched by prefix because EDGAR renders
#: several variants and **quoted form types are never normalised** -- `10-K` is
#: not `10-K405`, and the same rule applies here.
EXIT_FORM_PREFIXES = ("25", "15")

#: How far back from the stop a filer-name change still counts as bearing on
#: *this* silence. **Not unbounded, and the bound is load-bearing.** Measured
#: 2026-11-15: CIK 104894 files as `WASHINGTON REAL ESTATE INVESTMENT TRUST`
#: until 2022-10-03 and as `Elme Communities` from 2022-10-17. A caller passing
#: a few years of filings would therefore see a rename in every ELME window and
#: read a 2026 dissolution as a 2022 ticker move. ELME itself survives that only
#: because the exit check runs first -- a company that renamed years ago, kept
#: filing and went quiet without a Form 25 or 15 would not.
#:
#: 180 days is generous for the thing being detected: a ticker follows a rename
#: by days or weeks. It is not a claim that renames older than that never matter,
#: only that they are not evidence about *this* stop.
RENAME_WINDOW_DAYS = 180

#: How far from the stop an exit filing still counts, in days either side. A
#: Form 25 precedes the last print and a Form 15 follows it, so the window is
#: deliberately two-sided: ELME's ``25-NSE`` came 10 days before its last print
#: and its ``15-12G`` one day after.
EXIT_WINDOW = (45, 45)

#: How far a silence may sit from a *recorded* rename's effective date and still
#: be closed by it, in days either side. Measured on the case it was written
#: for: MGPI became CASK on 2026-11-02 and the vendor kept serving the old symbol
#: until 2026-11-10, eight days after. The same two-sided 45 days as
#: `EXIT_WINDOW`, for the same reason -- the old symbol can stop before the
#: change or linger after it -- and bounded, because a rename recorded for
#: November says nothing about the same symbol going quiet a year later.
RECORDED_RENAME_DAYS = 45


class SilenceVerdict(StrEnum):
    """What the filings say about a symbol that stopped printing."""

    #: A Form 25 or Form 15 near the stop. The silence is a real exit.
    EXIT_CORROBORATED = "exit_corroborated"
    #: The registrant kept filing after the stop and **its name changed**. A
    #: strong lead that the ticker moved rather than the company ending.
    RENAMED_AND_STILL_FILING = "renamed_and_still_filing"
    #: The registrant kept filing after the stop under the same name. Not an
    #: exit either -- but the reason the prices stopped is not in these forms.
    STILL_FILING = "still_filing"
    #: The index cannot answer. **Never conflated with "no exit found".**
    UNRESOLVED = "unresolved"

    @property
    def contradicts_an_exit(self) -> bool:
        """Whether writing this silence into a corpus as a delisting would be wrong.

        ``UNRESOLVED`` is deliberately **not** included. Not knowing is not the
        same as knowing it is alive, and a caller that treated the two alike
        would reintroduce the guess this module exists to remove.
        """
        return self in (SilenceVerdict.RENAMED_AND_STILL_FILING, SilenceVerdict.STILL_FILING)


@dataclass(frozen=True, slots=True)
class SilenceFinding:
    """One silent symbol, and what the filing index says about it."""

    symbol: str
    cik: int | None
    stop: dt.date | None
    verdict: SilenceVerdict
    #: Why, in a sentence a person can act on. Always populated, including --
    #: especially -- for ``UNRESOLVED``, where *which* gap stopped the answer is
    #: the actionable part.
    reason: str
    evidence: tuple[str, ...] = ()

    def describe(self) -> str:
        head = f"{self.symbol:<8} {self.verdict:<26} {self.reason}"
        return "\n".join([head, *(f"           {item}" for item in self.evidence)])


@dataclass(frozen=True, slots=True)
class RenamedSilence:
    """A silence closed by a rename already recorded and approved.

    Not a `SilenceVerdict`: a verdict is what the *filing index* says, and this
    is what a person already decided from the registrant's own filing
    (``docs/research/ticker_changes.json``, read by `tradeit.forward.renames`).
    Keeping the two apart means the classifier's evidence is never mistaken for
    an adjudication, and the reverse.
    """

    symbol: str
    new_ticker: str
    effective: dt.date
    stop: dt.date
    resumed_through: dt.date

    def describe(self) -> str:
        return (
            f"{self.symbol:<8} {'renamed (recorded)':<26} now {self.new_ticker} from "
            f"{self.effective}; last {self.symbol} print {self.stop}, {self.new_ticker} "
            f"printing through {self.resumed_through}. Closed, not a delisting."
        )


def explained_by_renames(
    silent: Mapping[str, dt.date | None],
    renames: Iterable[tuple[str, str, dt.date]],
    last_print: Mapping[str, dt.date | None],
    *,
    days: int = RECORDED_RENAME_DAYS,
) -> dict[str, RenamedSilence]:
    """The silent symbols a recorded rename accounts for.

    ``renames`` is ``(old ticker, new ticker, effective)`` for renames **already
    admitted** against the corpus -- the caller checks identity; this checks
    only that the silence is the one the rename describes. A silence is closed
    when, and only when:

    * it is the rename's old ticker;
    * it stopped within ``days`` of the effective date -- a stop far from the
      rename is a different event, and closing it would hide a real exit;
    * the new ticker has printed **on or after** the stop. Without that the
      rename is a claim about a symbol nobody has seen trade, and the silence
      stays in the report for a person.

    Anything else is left for `classify_silences`, which still reads the filing
    index for it. Failing to close a silence costs a line of noise; closing one
    wrongly removes a delisting from the one record built to keep them.
    """
    out: dict[str, RenamedSilence] = {}
    for old, new, effective in renames:
        if old not in silent:
            continue
        stop = silent[old]
        if stop is None or abs((stop - effective).days) > days:
            continue
        resumed = last_print.get(new)
        if resumed is None or resumed < stop:
            continue
        out[old] = RenamedSilence(old, new, effective, stop, resumed)
    return out


def _is_exit_form(form: str) -> bool:
    bare = form.strip().upper()
    return any(
        bare == p or bare.startswith(f"{p}-") or bare.startswith(f"{p}F")
        for p in EXIT_FORM_PREFIXES
    )


def classify_silence(
    symbol: str,
    cik: int | None,
    stop: dt.date | None,
    filings: Sequence[tuple[str, dt.date, str]],
    *,
    index_through: dt.date | None,
    window: tuple[int, int] = EXIT_WINDOW,
    rename_window: int = RENAME_WINDOW_DAYS,
) -> SilenceFinding:
    """Classify one symbol that stopped printing on ``stop``.

    ``filings`` is ``(form type, filed date, filer name)`` for the registrant,
    in any order. ``index_through`` is the newest filing date the index holds
    *overall* -- not for this registrant -- which is what says whether the index
    is new enough to be asked.

    **Checked in this order, and the order is the design:**

    1. No stop, or no CIK → ``UNRESOLVED``. Nothing can be said. No stop is
       said first: a ticker dead before the record began usually has no holder
       either, and "never printed" is the cause of both.
    2. ``index_through`` before the stop → ``UNRESOLVED``. The index predates
       the event; "no exit found" here would be a statement about our download
       schedule dressed up as a statement about the company.
    3. A Form 25 or 15 within the window → ``EXIT_CORROBORATED``. Checked
       **before** the still-filing tests, because a deregistering company files
       on the way out: ELME filed three 8-Ks and a ``15-12G`` after its last
       print, and a still-filing test that ran first would have called a
       completed dissolution alive.
    4. Filings after the stop → still filing, and **renamed** when the filer
       name differs across the stop.
    5. Otherwise ``UNRESOLVED``.
    """
    if stop is None:
        return SilenceFinding(
            symbol,
            cik,
            stop,
            SilenceVerdict.UNRESOLVED,
            "the symbol never printed, so there is no stop to explain",
        )
    if cik is None:
        return SilenceFinding(
            symbol, cik, stop, SilenceVerdict.UNRESOLVED, "no CIK resolves for this symbol"
        )
    if index_through is None or index_through < stop:
        held = index_through.isoformat() if index_through else "nothing"
        return SilenceFinding(
            symbol,
            cik,
            stop,
            SilenceVerdict.UNRESOLVED,
            f"the filing index reaches only {held}, before the silence on {stop}; "
            "refresh it before reading this as evidence of anything",
        )

    # No `before` list: the rename test compares across the whole window rather
    # than across the stop, for the reason recorded below.
    after = [f for f in filings if f[1] > stop]
    exits = [
        f
        for f in filings
        if _is_exit_form(f[0])
        and stop - dt.timedelta(days=window[0]) <= f[1] <= stop + dt.timedelta(days=window[1])
    ]
    if exits:
        return SilenceFinding(
            symbol,
            cik,
            stop,
            SilenceVerdict.EXIT_CORROBORATED,
            f"{len(exits)} exit filing(s) within {window[0]}/{window[1]} days of the stop",
            tuple(
                f"{form} filed {day} by {name}"
                for form, day, name in sorted(exits, key=lambda f: f[1])
            ),
        )
    if after:
        # **The rename is compared across the whole window, not across the
        # stop.** The obvious test -- does the name after the stop differ from
        # the name before it -- was the first version and it *missed MGPI*,
        # which is the case this module was written for. MGPI's registrant
        # began filing as `SEMPREON, INC` on 2026-11-06 and the vendor kept
        # printing MGPI bars until 2026-11-10, so the new name sat on both
        # sides of the stop and the straddle test saw no change.
        #
        # A ticker follows a rename by days or weeks; it does not change on the
        # same morning. Any test anchored on the stop therefore misses the
        # ordinary case, and the honest comparison is earliest name against
        # latest **within `rename_window` days of the stop** -- bounded, because
        # an unbounded comparison reports a years-old rename as evidence about
        # today. See `RENAME_WINDOW_DAYS`.
        recent = sorted(
            (f for f in filings if f[1] >= stop - dt.timedelta(days=rename_window)),
            key=lambda f: f[1],
        )
        first_name = recent[0][2].strip() if recent else ""
        last_name = recent[-1][2].strip() if recent else ""
        renamed = bool(first_name) and first_name.casefold() != last_name.casefold()
        evidence = tuple(
            f"{form} filed {day} by {name}"
            for form, day, name in sorted(after, key=lambda f: f[1])[-4:]
        )
        if renamed:
            return SilenceFinding(
                symbol,
                cik,
                stop,
                SilenceVerdict.RENAMED_AND_STILL_FILING,
                f"no exit filing, and the registrant's filings move from {first_name!r} "
                f"to {last_name!r} across this window: the ticker probably moved, so "
                "this silence is very likely NOT a delisting",
                evidence,
            )
        return SilenceFinding(
            symbol,
            cik,
            stop,
            SilenceVerdict.STILL_FILING,
            f"no exit filing and {len(after)} filing(s) after the stop: the registrant "
            "is alive, so this silence is not a delisting and its cause is elsewhere",
            evidence,
        )
    return SilenceFinding(
        symbol,
        cik,
        stop,
        SilenceVerdict.UNRESOLVED,
        "the index holds no filing after the stop and no exit filing near it",
    )


def classify_silences(
    silent: Mapping[str, tuple[int | None, dt.date | None]],
    filings_by_cik: Mapping[int, Sequence[tuple[str, dt.date, str]]],
    *,
    index_through: dt.date | None,
) -> list[SilenceFinding]:
    """Classify every silent symbol, worst-news first.

    Ordered so the finding that would corrupt the record -- a silence that is
    **not** an exit -- is read before the ones that are routine. A report whose
    first line is the boring case is a report read to the second line.
    """
    order = {
        SilenceVerdict.RENAMED_AND_STILL_FILING: 0,
        SilenceVerdict.STILL_FILING: 1,
        SilenceVerdict.UNRESOLVED: 2,
        SilenceVerdict.EXIT_CORROBORATED: 3,
    }
    findings = [
        classify_silence(
            symbol, cik, stop, list(filings_by_cik.get(cik or -1, ())), index_through=index_through
        )
        for symbol, (cik, stop) in silent.items()
    ]
    findings.sort(key=lambda f: (order[f.verdict], f.symbol))
    return findings


def index_through(rows: Iterable[tuple[str, dt.date, str]]) -> dt.date | None:
    """The newest filing date an index holds, measured rather than declared.

    Read from the rows themselves instead of the file's ``Last Data Received``
    header: the header is the vendor's claim about its own file, and this module
    exists because a claim like that went three months out of date without
    anyone noticing. ``None`` when there are no rows at all.
    """
    newest: dt.date | None = None
    for _form, day, _name in rows:
        if newest is None or day > newest:
            newest = day
    return newest


def quarters_covering(since: dt.date, until: dt.date) -> list[tuple[int, int]]:
    """Every ``(year, quarter)`` touching ``since..until``, inclusive.

    The index is one file per quarter and the whole archive is 32 years, about
    1.3 GB of text. A silence is days old, so reading more than the quarters
    that could hold its filings is wasted work -- and a nightly job that takes
    minutes is a nightly job somebody turns off.
    """
    if until < since:
        since, until = until, since
    out: list[tuple[int, int]] = []
    year, quarter = since.year, (since.month - 1) // 3 + 1
    while (year, quarter) <= (until.year, (until.month - 1) // 3 + 1):
        out.append((year, quarter))
        quarter += 1
        if quarter == 5:
            year, quarter = year + 1, 1
    return out


def load_index_filings(
    index_root: object,
    *,
    since: dt.date,
    until: dt.date,
    ciks: Iterable[int] | None = None,
) -> tuple[dict[int, list[tuple[str, dt.date, str]]], dt.date | None]:
    """Read the quarters covering a window and return filings plus the index's age.

    Returns ``(filings_by_cik, index_through)``. ``index_through`` is the newest
    filing date seen **across every row read**, not per registrant: it answers
    *"how current is this index"*, which is the question
    :func:`classify_silence` checks before it will say anything at all.

    ``ciks`` narrows what is kept. Rows for other registrants are still read --
    they are what establishes ``index_through`` -- but not retained, because a
    quarter holds 300,000 rows and the caller wants four.

    A missing quarter is not an error here; it is the coverage fact that makes
    ``index_through`` older, which is exactly how the staleness that hid for
    three months becomes visible.
    """
    from tradeit.edgar.index import IndexQuarter, LocalFullIndexSource

    wanted = set(ciks) if ciks is not None else None
    covering = quarters_covering(since, until)
    if not covering:
        return {}, None
    source = LocalFullIndexSource(root=index_root)  # type: ignore[arg-type]
    first, last = covering[0], covering[-1]
    by_cik: dict[int, list[tuple[str, dt.date, str]]] = {}
    newest: dt.date | None = None
    for row in source.rows(IndexQuarter(*first), IndexQuarter(*last)):
        if newest is None or row.filed_at > newest:
            newest = row.filed_at
        if wanted is not None and row.cik not in wanted:
            continue
        by_cik.setdefault(row.cik, []).append((row.form_type, row.filed_at, row.company_name))
    return by_cik, newest
