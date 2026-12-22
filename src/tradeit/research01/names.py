"""Every name an issuer has filed under, with dates, beside the recorded one.

``issuers.display_name`` is **point-in-time** (data dictionary §0.4): the name
the registrant's most recent index row carried *when the corpus was seeded*.
Ionis is ``ISIS PHARMACEUTICALS INC``, Meta is ``FACEBOOK INC``, BlackBerry is
``RESEARCH IN MOTION LTD``. That is the right thing for the column to hold --
it is what the identity evidence was read against -- and the wrong thing to
put at the top of a stock's page, where a reader takes it for the company's
name and either distrusts the page or believes the 2009 name.

So this module adds a **separate** table, :data:`TABLE`: for each issuer with
a CIK, the run of names its rows in EDGAR's quarterly full-index carried, each
**verbatim** with the first and last date it was filed under. A *spell* is one
unbroken run of one name; a company that went A, then B, then back to A has
three.

**Which name a security shows depends on whether it still trades.**

- *Still trading*: the newest name. ``Meta Platforms, Inc.``, not Facebook.
- *Stopped trading*: the name in force **before its last day**. The obvious
  rule -- newest name for everyone -- was tried first and was wrong for the
  very securities this corpus exists to keep: after a takeover or a bankruptcy
  the registrant often lives on as a shell, so Hornbeck Offshore became
  ``Hercules Sub LLC``, Time Warner ``WARNER MEDIA, LLC`` and the old General
  Motors ``Motors Liquidation Co``. Those are true names, and the wrong label
  for a stock nobody ever traded under them. *Strictly* before, because a
  merger that closes on the delisting day renames the registrant that day;
  and the last day is the earlier of the ticker's end and the last priced
  session (:func:`stopped_on_sql`).

**Search matches every spell**, so a renamed company is found by any name it
ever filed under -- the trap of §0.4, where a search for "Meta" returned
nothing and looked like absence.

Alternatives rejected, recorded so nobody silently reverses them:

- **Overwriting ``display_name``.** It would change what the corpus claims,
  break §0.4 for every note and query written against it, and discard the name
  that identity decisions were made under.
- **The SEC's ``company_tickers.json``.** It names only companies listed
  today, so every delisted issuer would keep its stale name; it is a snapshot
  needing a fetch, where the full-index is already refreshed nightly by the
  capture run; and it maps tickers to companies, which invites exactly the
  splice this corpus exists to prevent.
- **A vendor's company name.** Not evidence the registrant gave, and not free.

**A name is a label, not an identifier.** Nothing decides identity on it, here
or anywhere -- matching company names establishes nothing.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from tradeit.edgar.index import (
    EDGAR_FIRST_QUARTER,
    IndexQuarter,
    LocalFullIndexSource,
    parse_index,
    quarters,
)

__all__ = [
    "TABLE",
    "NamesBuildReport",
    "Spell",
    "build_names",
    "earlier_name",
    "name_match_sql",
    "name_sql",
    "names_ready",
    "spells_from",
    "stopped_on_sql",
]

TABLE = "issuer_name_spells"

#: Built by an earlier version of this module, which kept only the newest name.
#: Dropped on rebuild so no reader finds a stale second answer beside this one.
_SUPERSEDED = "issuer_latest_name"

_CREATE = f"""
create table if not exists {TABLE} (
    issuer_id     integer not null,
    cik           integer not null,
    name          text    not null,
    first_filed   text    not null,
    last_filed    text    not null,
    filings       integer not null,
    built_at      text    not null
)
"""
_INDEX = f"create index if not exists ix_{TABLE}_issuer on {TABLE} (issuer_id, first_filed)"


@dataclass(frozen=True)
class Spell:
    name: str
    first_filed: dt.date
    last_filed: dt.date
    filings: int
    cik: int


def spells_from(sightings: list[Spell]) -> list[Spell]:
    """Merge one issuer's per-quarter sightings into unbroken runs of a name.

    A sighting is one name's first and last date within one quarter (and one
    CIK). Sorted by first date, consecutive sightings of the same name join;
    a different name in between starts a new spell, so A, B, A is three.
    """
    out: list[Spell] = []
    for s in sorted(sightings, key=lambda x: (x.first_filed, x.last_filed, x.name)):
        if out and out[-1].name == s.name:
            held = out[-1]
            out[-1] = Spell(
                held.name,
                held.first_filed,
                max(held.last_filed, s.last_filed),
                held.filings + s.filings,
                held.cik,
            )
        else:
            out.append(s)
    return out


@dataclass
class NamesBuildReport:
    issuers_with_cik: int
    named: int = 0
    spells: int = 0
    renamed: int = 0
    newest_quarter: str = ""
    quarters_read: int = 0
    missing_quarters: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def describe(self) -> str:
        lines = [
            f"issuers with a CIK         : {self.issuers_with_cik:,}",
            f"named from the index       : {self.named:,}",
            f"no index row found         : {self.issuers_with_cik - self.named:,} "
            "(they keep the recorded name)",
            f"names recorded (spells)    : {self.spells:,}",
            f"newest name differs from the recorded one : {self.renamed:,}",
            f"newest quarter read        : {self.newest_quarter}",
            f"quarters read              : {self.quarters_read}",
            f"took                       : {self.seconds:,.0f}s",
        ]
        if self.missing_quarters:
            lines.append(f"quarters missing on disk   : {', '.join(self.missing_quarters)}")
        return "\n".join(lines)


def _quarter_of(day: dt.date) -> IndexQuarter:
    return IndexQuarter(day.year, (day.month - 1) // 3 + 1)


def _previous(quarter: IndexQuarter) -> IndexQuarter:
    if quarter.quarter == 1:
        return IndexQuarter(quarter.year - 1, 4)
    return IndexQuarter(quarter.year, quarter.quarter - 1)


def build_names(
    session: Session,
    index_root: Path,
    *,
    today: dt.date | None = None,
    progress: Callable[[str], None] | None = None,
) -> NamesBuildReport:
    """Rebuild :data:`TABLE` from every quarter of the full-index on disk.

    A quarter that is absent is recorded and skipped; a quarter that is present
    and unreadable raises, inside the parser -- an unreadable file reported as
    "no rows" would leave a stale name standing and look like evidence that
    the name had not changed.
    """
    say = progress or (lambda _line: None)
    started = time.monotonic()

    wanted: dict[int, int] = {
        int(cik): int(iid)
        for cik, iid in session.execute(
            text(
                "select value_normalized, issuer_id from issuer_identifiers "
                "where namespace = 'sec_cik'"
            )
        ).all()
    }
    report = NamesBuildReport(issuers_with_cik=len(set(wanted.values())))

    source = LocalFullIndexSource(index_root)
    first = IndexQuarter(*EDGAR_FIRST_QUARTER)
    end = _quarter_of(today or dt.datetime.now(dt.UTC).date())
    # Start from the newest quarter actually on disk. Quarters after it are
    # not gaps, only the future or a refresh not yet run; gaps behind it are a
    # coverage fact and are reported.
    while end > first and not source.path_for(end).exists():
        end = _previous(end)
    report.newest_quarter = end.label

    sightings: dict[int, list[Spell]] = {}
    for quarter in quarters(first, end):
        path = source.path_for(quarter)
        if not path.exists():
            report.missing_quarters.append(quarter.label)
            continue
        parsed = parse_index(path.read_text(encoding="latin-1"), quarter_label=quarter.label)
        report.quarters_read += 1
        seen: dict[tuple[int, int, str], list[dt.date | int]] = {}
        for row in parsed.rows:
            iid = wanted.get(row.cik)
            if iid is None:
                continue
            key = (iid, row.cik, row.company_name)
            held = seen.get(key)
            if held is None:
                seen[key] = [row.filed_at, row.filed_at, 1]
            else:
                lo, hi, n = held
                assert isinstance(lo, dt.date) and isinstance(hi, dt.date) and isinstance(n, int)
                seen[key] = [min(lo, row.filed_at), max(hi, row.filed_at), n + 1]
        for (iid, cik, name), (lo, hi, n) in seen.items():
            assert isinstance(lo, dt.date) and isinstance(hi, dt.date) and isinstance(n, int)
            sightings.setdefault(iid, []).append(Spell(name, lo, hi, n, cik))
        if report.quarters_read % 8 == 0:
            say(f"  {quarter.label}: {len(sightings):,} issuers seen so far")

    recorded = {
        int(iid): str(name)
        for iid, name in session.execute(text("select issuer_id, display_name from issuers")).all()
    }
    built_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    session.execute(text(f"drop table if exists {_SUPERSEDED}"))
    session.execute(text(_CREATE))
    session.execute(text(_INDEX))
    session.execute(text(f"delete from {TABLE}"))
    rows: list[dict[str, object]] = []
    for iid, found in sightings.items():
        spells = spells_from(found)
        report.spells += len(spells)
        if earlier_name(spells[-1].name, recorded.get(iid)):
            report.renamed += 1
        rows.extend(
            {
                "iid": iid,
                "cik": s.cik,
                "name": s.name,
                "first": s.first_filed.isoformat(),
                "last": s.last_filed.isoformat(),
                "n": s.filings,
                "built_at": built_at,
            }
            for s in spells
        )
    if rows:
        session.execute(
            text(
                f"insert into {TABLE} (issuer_id, cik, name, first_filed, last_filed, "
                "filings, built_at) values (:iid, :cik, :name, :first, :last, :n, :built_at)"
            ),
            rows,
        )
    session.commit()

    report.named = len(sightings)
    report.seconds = time.monotonic() - started
    return report


# -- reading ------------------------------------------------------------------


def names_ready(session: Session) -> bool:
    """Whether :data:`TABLE` exists in this corpus."""
    return inspect(session.get_bind()).has_table(TABLE)


def name_sql(ready: bool, issuer_id: str, last_day: str, fallback: str) -> str:
    """A SQL expression for the name a security should be shown under.

    ``last_day`` is the security's last trading day as a SQL expression, NULL
    when it still trades: NULL takes the newest spell, a date takes the spell
    in force strictly before it. ``fallback`` -- the recorded name -- is used
    when the table is absent or no spell began before that day, which happens
    for a security that stopped trading before EDGAR's index begins.
    """
    if not ready:
        return fallback
    return (
        f"coalesce((select ns.name from {TABLE} ns where ns.issuer_id = {issuer_id} "
        f"and ({last_day} is null or ns.first_filed < {last_day}) "
        f"order by ns.first_filed desc limit 1), {fallback})"
    )


def stopped_on_sql(session: Session, security_id: str, is_current: str, last_day: str) -> str:
    """The day before which a stopped security's name is read; NULL if it trades.

    The **earlier** of its ticker's last day and its last priced session. The
    ticker interval alone was tried first and named Time Warner ``WARNER
    MEDIA, LLC``: its last price is 2018-06-15, the registrant was renamed on
    the 18th, and the corpus's ticker interval runs on to 2018-07-05.
    """
    last = last_day
    if inspect(session.get_bind()).has_table("security_summary"):
        priced = (
            "(select sl.last_session from security_summary sl "
            f"where sl.security_id = {security_id})"
        )
        last = f"min(coalesce({priced}, {last_day}), coalesce({last_day}, {priced}))"
    return f"case when {is_current} then null else {last} end"


def name_match_sql(ready: bool, issuer_id: str, param: str) -> str:
    """``or exists(...)`` matching any name the issuer ever filed under."""
    if not ready:
        return ""
    return (
        f" or exists (select 1 from {TABLE} ns where ns.issuer_id = {issuer_id} "
        f"and ns.name like {param} collate nocase)"
    )


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def earlier_name(shown: str | None, recorded: str | None) -> str | None:
    """The recorded name, when it says something the shown one does not.

    ``ALPHABET INC.`` and ``Alphabet Inc.`` are one name written two ways, and
    ``Apple Inc. (formerly Apple Computer, Inc.)`` already contains the shown
    one; neither is worth a second line. ``FACEBOOK INC`` beside
    ``Meta Platforms, Inc.`` is.
    """
    if not shown or not recorded:
        return None
    a, b = _squash(shown), _squash(recorded)
    if not a or not b or a in b or b in a:
        return None
    return recorded
