"""What the watched companies have told the SEC, asked every night and kept.

A US-listed company must report a major event -- results, a departure at the
top, a merger, a bankruptcy -- on Form 8-K, usually within four business days;
a foreign issuer uses Form 6-K. Until 2026-12-16 nothing in TradeIt read them
as they happened, so a book could buy a company the week its chief executive
left and no screen said so.

**Where it is read from.** ``data.sec.gov/submissions/CIK##########.json``, the
SEC's own list of one registrant's filings. One request per company gives the
form, the 8-K item numbers, the document and the acceptance time to the second.
Rejected: the quarterly index the job already downloads, which carries no item
numbers, no time of day, and reaches this machine a night later.

**Nothing here trades, and nothing that trades reads this.** A rule built on
news is separately gated (`docs/ROADMAP.md`, *News-driven signals*), and its
first condition is a record of what was public and *when*. This is that record
being started, not the rule.

What the record must never get wrong
------------------------------------

**When it became public.** The feed's ``acceptanceDateTime`` is UTC: measured
2026-12-16 against three filings' own headers, which state Eastern time, and
equal to the second. But a filing accepted after 17:30 Eastern is dated, and
released, the next business day. Reading its acceptance as its publication
would let a later test act on the evening before -- so when the filing date is
after the acceptance date, ``public_at`` is 06:00 Eastern on the filing date and
marked ``estimated``, unless this job saw it sooner.

**Whose it is.** A company is the issuer the corpus gives the security that
held the ticker *today*, never whoever the ticker matches first: a lookup that
ignored dates, which the silence report used until 2026-12-16, answered ``None``
for 45 of the 195 watched stocks, and this one for none. The feed must then name the company asked
about, or it is refused.

**Whether we asked.** Every company gets a row in ``announcement_checks`` on
every run, including the ones that failed. "No announcement" and "nobody
looked" are different answers, and only that row tells them apart.

**One year, not the decade the feed offers.** The older filings can be fetched
again on any day, so nothing is lost by leaving them; kept here, a history for
195 stocks *that are listed now* would be survivors only, beside a record whose
whole value is that it is not.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from tradeit.core.enums import KnowledgeTimeSource
from tradeit.edgar.fetching import DEFAULT_RATE, RateGate
from tradeit.forward.identity import TickerAlias, resolve_as_of
from tradeit.forward.renames import admitted_renames, load_changes
from tradeit.storage.tables import AnnouncementCheck, CompanyAnnouncement

__all__ = [
    "ANNOUNCEMENT_FORMS",
    "HISTORY",
    "AnnouncementReport",
    "CheckStatus",
    "FeedRefused",
    "Filed",
    "SecRefusedUs",
    "Watched",
    "capture_announcements",
    "fetch_submissions",
    "parse_submissions",
    "public_instant",
    "resolve_watched",
]

#: Verbatim form types. ``8-K/A`` amends an earlier report and is kept apart.
ANNOUNCEMENT_FORMS = frozenset({"8-K", "8-K/A", "6-K", "6-K/A"})
HISTORY = dt.timedelta(days=365)
SOURCE = "sec_submissions"
TIMEOUT_SECONDS = 60

_EASTERN = ZoneInfo("America/New_York")
#: When EDGAR opens, and releases what arrived after 17:30 the evening before.
_RELEASE = dt.time(6, 0)
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
#: A file name and nothing else: it is put into a link a person will follow.
_DOCUMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
_COLUMNS = (
    "accessionNumber",
    "filingDate",
    "reportDate",
    "acceptanceDateTime",
    "form",
    "items",
    "primaryDocument",
)


class FeedRefused(ValueError):
    """The response is not this company's filing list. The message says why."""


class SecRefusedUs(RuntimeError):
    """sec.gov is declining to serve this address. Stop asking, for everyone."""


class CheckStatus:
    """What became of asking about one company. Stored, so spelled once."""

    OK = "ok"
    FAILED = "failed"
    #: Nobody could be asked: the ticker resolves to no single company.
    UNIDENTIFIED = "unidentified"


@dataclass(frozen=True, slots=True)
class Watched:
    """One watched stock, and the SEC registrant behind it today."""

    symbol: str
    security_id: int | None
    cik: int | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Filed:
    """One announcement, as the feed states it."""

    accession: str
    form_type: str
    #: The 8-K item numbers verbatim, comma-separated. ``None`` on a 6-K, which
    #: has none.
    items: str | None
    filed_on: dt.date
    accepted_at: dt.datetime
    #: The date of the earliest event reported, when the filer gives one.
    reported_on: dt.date | None
    document: str | None


@dataclass(frozen=True, slots=True)
class Feed:
    cik: int
    tickers: tuple[str, ...]
    announcements: tuple[Filed, ...]
    #: The newest filing of *any* form: how current the feed itself is.
    latest_filing_on: dt.date | None
    #: The oldest filing in this response, when older ones sit in another file.
    #: ``None`` when the response holds everything the company ever filed.
    oldest_filing_on: dt.date | None


def _day(value: object) -> dt.date | None:
    raw = str(value or "").strip()
    return dt.date.fromisoformat(raw) if raw else None


def _instant(value: object) -> dt.datetime:
    moment = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        # The feed has always said Z. One that stops saying it has changed, and
        # guessing a zone would move every announcement by hours.
        raise FeedRefused(f"an acceptance time without a time zone: {value!r}")
    return moment.astimezone(dt.UTC)


def parse_submissions(body: str, *, cik: int) -> Feed:
    """Read one registrant's feed, or raise :class:`FeedRefused`.

    Refused whole rather than row by row. A feed with one unreadable line is a
    feed that has changed, and skipping the line would report "no announcement"
    about the one that could not be read.
    """
    try:
        data = json.loads(body)
        held_by = int(data["cik"])
        recent = data["filings"]["recent"]
        columns = {name: list(recent[name]) for name in _COLUMNS}
        older = list(data["filings"].get("files") or [])
        tickers = tuple(str(t) for t in data.get("tickers") or () if t)
    except (KeyError, TypeError, ValueError) as exc:
        # A throttle page arrives as HTML with status 200 and lands here.
        raise FeedRefused(f"not a filing list ({type(exc).__name__})") from exc
    if held_by != cik:
        raise FeedRefused(f"asked about CIK {cik} and was sent CIK {held_by}")
    if len({len(values) for values in columns.values()}) != 1:
        raise FeedRefused("its columns have different lengths, so its rows cannot be paired")

    announcements: list[Filed] = []
    days: list[dt.date] = []
    try:
        for row in zip(*(columns[name] for name in _COLUMNS), strict=True):
            accession, filed, reported, accepted, form, items, document = row
            filed_on = dt.date.fromisoformat(str(filed))
            days.append(filed_on)
            if form not in ANNOUNCEMENT_FORMS:
                continue
            if not _ACCESSION.fullmatch(str(accession)):
                raise FeedRefused(f"an accession number that is not one: {accession!r}")
            name = str(document or "")
            announcements.append(
                Filed(
                    accession=str(accession),
                    form_type=str(form),
                    items=str(items).strip() or None if items else None,
                    filed_on=filed_on,
                    accepted_at=_instant(accepted),
                    reported_on=_day(reported),
                    document=name if _DOCUMENT.fullmatch(name) else None,
                )
            )
    except FeedRefused:
        raise
    except (TypeError, ValueError) as exc:
        raise FeedRefused(f"a row it cannot read ({exc})") from exc
    return Feed(
        cik=held_by,
        tickers=tickers,
        announcements=tuple(announcements),
        latest_filing_on=max(days, default=None),
        oldest_filing_on=min(days, default=None) if older else None,
    )


def public_instant(
    filed: Filed, *, seen_at: dt.datetime
) -> tuple[dt.datetime, KnowledgeTimeSource]:
    """When anybody could first read it, and how that is known.

    See the module docstring: an evening filing is released the next business
    day, so its acceptance is hours before its publication. ``seen_at`` caps the
    estimate, because what this job has read was public by then.
    """
    if filed.filed_on <= filed.accepted_at.astimezone(_EASTERN).date():
        return filed.accepted_at, KnowledgeTimeSource.REPORTED
    released = dt.datetime.combine(filed.filed_on, _RELEASE, _EASTERN).astimezone(dt.UTC)
    return min(released, max(seen_at, filed.accepted_at)), KnowledgeTimeSource.ESTIMATED


def fetch_submissions(cik: int, *, user_agent: str) -> str:
    """GET one registrant's feed. Raises on anything but success.

    ``user_agent`` is required and never logged: SEC fair-access guidance asks
    for an identifying one, and it carries contact details.
    """
    import gzip
    import urllib.error
    import urllib.request

    if not user_agent.strip():
        raise ValueError("refusing to ask sec.gov without an identifying User-Agent")
    # Built from one integer against a fixed https host, never from a response.
    request = urllib.request.Request(
        f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json",
        headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
            if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw = gzip.decompress(raw)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise SecRefusedUs(f"sec.gov answered HTTP {exc.code}") from exc
        raise
    body: str = raw.decode("utf-8")
    return body


def _as_day(raw: object) -> dt.date:
    return raw if isinstance(raw, dt.date) else dt.date.fromisoformat(str(raw)[:10])


def resolve_watched(corpus: Session, symbols: Sequence[str], *, as_of: dt.date) -> list[Watched]:
    """Each watched ticker's security and SEC registrant on ``as_of``, or why not."""
    aliases = [
        TickerAlias(
            ticker=str(ticker),
            security_id=int(security_id),
            valid_from=_as_day(valid_from),
            valid_to=_as_day(valid_to) if valid_to else None,
        )
        for ticker, security_id, valid_from, valid_to in corpus.execute(
            text(
                "select alias_value, security_id, valid_from, valid_to from symbol_aliases "
                "where alias_kind = 'ticker' and alias_value in :t"
            ).bindparams(bindparam("t", value=list(symbols), expanding=True))
        ).all()
    ]
    # A rename after the corpus ends (MGPI to CASK), as the capture reads it.
    renames, _ = admitted_renames(corpus, load_changes())
    aliases.extend(alias for alias in renames if alias.ticker in symbols)
    held, unresolved = resolve_as_of(aliases, symbols, as_of=as_of)

    ciks: dict[int, set[int]] = {}
    for security_id, value in corpus.execute(
        text(
            "select s.security_id, ii.value from securities s "
            "join issuer_identifiers ii on ii.issuer_id = s.issuer_id "
            "where ii.namespace = 'sec_cik' and s.security_id in :s"
        ).bindparams(bindparam("s", value=sorted(held.values()), expanding=True))
    ).all():
        if str(value).strip().isdigit():
            ciks.setdefault(int(security_id), set()).add(int(value))

    out: list[Watched] = []
    for symbol in symbols:
        security_id = held.get(symbol)
        if security_id is None:
            out.append(Watched(symbol, None, None, f"ticker {unresolved[symbol]}"))
            continue
        found = ciks.get(security_id, set())
        if len(found) != 1:
            why = "no SEC registrant recorded" if not found else "several SEC registrants recorded"
            out.append(Watched(symbol, security_id, None, why))
            continue
        out.append(Watched(symbol, security_id, next(iter(found))))
    return out


@dataclass(slots=True)
class AnnouncementReport:
    """What one run asked and what it learned."""

    asked_at: dt.datetime
    checked: int = 0
    new: list[tuple[str, Filed]] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    unidentified: list[tuple[str, str]] = field(default_factory=list)
    #: The SEC lists other tickers for the company: renamed, or off its
    #: exchange. Only its filings say which, so this is reported and no more.
    relisted: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    def describe(self) -> str:
        total = self.checked + len(self.failed) + len(self.unidentified)
        lines = [
            f"{self.checked} of {total} companies checked, {len(self.new)} new announcement(s)"
        ]
        recent = self.asked_at.date() - dt.timedelta(days=3)
        for symbol, filed in sorted(self.new, key=lambda n: n[1].accepted_at, reverse=True):
            if filed.filed_on >= recent:
                lines.append(
                    f"  {symbol:<6} {filed.filed_on} {filed.form_type} {filed.items or ''}"
                )
        lines += [f"  FAILED {symbol}: {why}" for symbol, why in self.failed]
        lines += [f"  not asked {symbol}: {why}" for symbol, why in self.unidentified]
        lines += [
            f"  the SEC lists {symbol} as {', '.join(tickers) or 'no ticker'}: renamed, or gone?"
            for symbol, tickers in self.relisted
        ]
        return "\n".join(lines)


def capture_announcements(
    session: Session,
    watched: Iterable[Watched],
    *,
    fetch: Callable[[int], str],
    asked_at: dt.datetime,
    gate: RateGate | None = None,
) -> AnnouncementReport:
    """Ask about every company, then write what came back. Never rewrites a row.

    **All the asking happens before any writing.** The asking takes most of a
    minute, and a transaction left open across it would hold the forward record
    against the dashboard for as long.

    One company's failure is recorded and the next is asked. A refusal of this
    *address* is not one company's failure: the rest are recorded as not
    answered and nothing more is sent.
    """
    pace = gate or RateGate(DEFAULT_RATE)
    report = AnnouncementReport(asked_at=asked_at)
    feeds: list[tuple[Watched, Feed | None, str | None]] = []
    stopped: str | None = None
    for company in watched:
        if company.security_id is None or company.cik is None:
            feeds.append((company, None, company.reason or "not identified"))
            continue
        if stopped is not None:
            feeds.append((company, None, stopped))
            continue
        pace.wait()
        try:
            feed = parse_submissions(fetch(company.cik), cik=company.cik)
            feeds.append((company, feed, None))
        except SecRefusedUs as exc:
            stopped = f"{exc}; not asked again tonight"
            feeds.append((company, None, stopped))
        except (OSError, ValueError) as exc:
            feeds.append((company, None, f"{type(exc).__name__}: {exc}"[:300]))

    since = asked_at.date() - HISTORY
    for company, answer, why in feeds:
        check = AnnouncementCheck(
            symbol=company.symbol,
            instrument_id=company.security_id,
            sec_cik=company.cik,
            asked_at=asked_at,
            note=why,
        )
        session.add(check)
        if answer is None or company.security_id is None:
            unidentified = company.security_id is None or company.cik is None
            check.status = CheckStatus.UNIDENTIFIED if unidentified else CheckStatus.FAILED
            bucket = report.unidentified if unidentified else report.failed
            bucket.append((company.symbol, why or "no answer"))
            continue
        check.status = CheckStatus.OK
        check.latest_filing_on = answer.latest_filing_on
        check.covers_from = max(since, answer.oldest_filing_on or since)
        report.checked += 1
        if company.symbol not in answer.tickers:
            report.relisted.append((company.symbol, answer.tickers))
            check.note = f"the SEC lists it as {', '.join(answer.tickers) or 'no ticker'}"
        held = set(
            session.execute(
                select(CompanyAnnouncement.accession).where(
                    CompanyAnnouncement.instrument_id == company.security_id
                )
            ).scalars()
        )
        fresh = [f for f in answer.announcements if f.filed_on >= since and f.accession not in held]
        for filed in fresh:
            public_at, basis = public_instant(filed, seen_at=asked_at)
            session.add(
                CompanyAnnouncement(
                    instrument_id=company.security_id,
                    sec_cik=answer.cik,
                    accession=filed.accession,
                    form_type=filed.form_type,
                    items=filed.items,
                    filed_on=filed.filed_on,
                    accepted_at=filed.accepted_at,
                    public_at=public_at,
                    public_at_source=str(basis),
                    reported_on=filed.reported_on,
                    document=filed.document,
                    first_seen_at=asked_at,
                    source=SOURCE,
                )
            )
            report.new.append((company.symbol, filed))
        check.new_announcements = len(fresh)
    session.commit()
    return report
