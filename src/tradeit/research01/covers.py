"""What an annual report's cover page says trades, under which symbol.

`research01.domicile` withholds every figure divided by a share count for a
company that files as a foreign one or is incorporated abroad, because such a
company often trades here as depositary receipts and its filed share count is
of its own shares. This module reads the evidence that resolves it: the
**cover page** of the company's latest annual report, where the SEC requires
each class registered on an exchange to be listed with its trading symbol
(``dei:Security12bTitle``, ``dei:TradingSymbol``).

From it, for the symbol a security trades under:

- a title naming **depositary** shares, with how many of the company's own
  shares each stands for ("each representing 2,000 Ordinary Shares"), gives
  the ratio to divide the filed share count by;
- a title naming the company's own shares, with no depositary class under the
  same symbol, means the filed count is of what trades;
- anything else -- the symbol absent, a ratio the reader cannot parse, two
  ratios that disagree -- leaves the figures withheld.

**Where it is read from.** The rendered cover the SEC builds from each
filing's inline XBRL, ``R1.htm`` beside the filing (about 80 KB, where the
annual report itself runs to megabytes and sec.gov ignores ``Range``). The
filing is found in the EDGAR full-index already on disk, so a company costs
one request. Each page is kept on disk beside a record of where and when it
was fetched; the table is rebuilt from those files, never from memory.

**Read by a program, not by a person.** These are not ``MANUAL_VERIFIED``
facts and nothing here makes them so. The reader is deliberately narrow and
refuses rather than guesses, because two cover pages fetched while building
it already showed the traps:

- Akari Therapeutics' cover says "American **Depository** Shares", misspelt,
  and lists its ordinary shares under the **same symbol** as its depositary
  shares (registered only to support them). So "depositary" is matched in
  both spellings, letters only, and a depositary class under the symbol
  decides the matter whatever else is listed there.
- Markup splits words: PDD's title arrives as "Americandepositary share
  representing four Class Aordinary shares" if tags are dropped rather than
  spaced. Tags are replaced with spaces, and the depositary test runs on the
  letters alone so a split word cannot hide it.

**A ratio is read only from "each" or "one" depositary share.** "Ten ADSs
representing one share" is a real form; read naively it gives one share per
receipt, ten times too many, so a title without "each" or "one ... share
representing" before the number is refused.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from tradeit.edgar.fetching import DEFAULT_RATE, RateGate
from tradeit.edgar.index import IndexQuarter, LocalFullIndexSource, parse_index, quarters

__all__ = [
    "ANNUAL_FORMS",
    "TABLE",
    "CoverClass",
    "CoversBuildReport",
    "FetchReport",
    "ParsedCover",
    "build_covers",
    "covers_ready",
    "fetch_covers",
    "is_depositary",
    "latest_annuals",
    "parse_cover",
    "shares_per_receipt",
]

TABLE = "issuer_annual_cover"

#: Annual reports whose cover lists the registered classes.
ANNUAL_FORMS = frozenset({"10-K", "10-KT", "20-F", "40-F"})

#: How far back the index is searched for a company's latest annual report.
SEARCH_YEARS = 3

#: Text sec.gov serves, with HTTP 200, instead of the page asked for.
_REFUSALS = ("Undeclared Automated Tool", "Request Rate Threshold Exceeded")

_CREATE = f"""
create table if not exists {TABLE} (
    issuer_id      integer not null,
    cik            integer not null,
    accession      text not null,
    form           text not null,
    filed          text not null,
    url            text not null,
    fetched_at     text,
    document_type  text,
    incorporation  text,
    title          text,
    symbol         text,
    status         text not null,
    built_at       text not null
)
"""
_INDEX = f"create index if not exists ix_{TABLE}_issuer on {TABLE} (issuer_id, filed)"


# -- reading one cover page ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CoverClass:
    """One registered class as the cover lists it. ``symbol`` is None when the
    cover flags it as having none."""

    title: str
    symbol: str | None


@dataclass(frozen=True, slots=True)
class ParsedCover:
    document_type: str | None
    incorporation: str | None
    classes: tuple[CoverClass, ...]


_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_FOOTNOTE = re.compile(r"^\[\d+\]$")


def _cell_text(raw: str) -> str:
    # Tags become spaces, not nothing: dropping them glued "Class A" to
    # "ordinary" on PDD's cover.
    return " ".join(html.unescape(_TAG.sub(" ", raw)).split())


def parse_cover(page: str) -> ParsedCover:
    """The document type, incorporation code and registered classes of an R1 page.

    Titles and symbols are paired by **column**, not by row order alone: some
    covers put each class in its own column under a member heading, and a
    footnote marker can occupy a column of its own (Akari's does).
    """
    page = re.sub(r"<script.*?</script>", " ", page, flags=re.S | re.I)
    document_type = incorporation = None
    classes: list[CoverClass] = []
    titles: dict[int, str] = {}
    #: Symbols given before any title. Check Point's, Infosys's and HCA's
    #: covers list the symbol first and the one class after it.
    lone: list[str] = []
    for row in _ROW.findall(page):
        cells = [_cell_text(c) for c in _CELL.findall(row)]
        if not cells:
            continue
        label = cells[0].lower()
        values = {i: c for i, c in enumerate(cells[1:], start=1) if c and not _FOOTNOTE.match(c)}
        if not values:
            continue
        first = values[min(values)]
        if label == "document type" and document_type is None:
            document_type = first
        elif label.startswith("entity incorporation, state or country code"):
            incorporation = incorporation or first
        elif label.startswith("title of 12(b) security"):
            if titles:  # a title with nothing to pair it with
                classes.extend(CoverClass(t, None) for t in titles.values())
            titles = dict(values)
        elif label.startswith("trading symbol") and titles:
            for col, title in titles.items():
                classes.append(CoverClass(title, values.get(col) or first))
            titles = {}
        elif label.startswith("trading symbol"):
            lone.extend(values.values())
        elif label.startswith("no trading symbol flag") and titles:
            classes.extend(CoverClass(t, None) for t in titles.values())
            titles = {}
    classes.extend(CoverClass(t, None) for t in titles.values())
    # A symbol given apart from any title is paired only when there is exactly
    # one of each: with two classes nothing says which it belongs to.
    if len(lone) == 1 and len(classes) == 1 and classes[0].symbol is None:
        classes = [CoverClass(classes[0].title, lone[0])]
    return ParsedCover(document_type, incorporation, tuple(classes))


def is_depositary(title: str) -> bool:
    """Whether a title names depositary shares or receipts, in either spelling."""
    letters = re.sub(r"[^a-z]", "", title.lower())
    return "depositary" in letters or "depository" in letters


_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "sixteen": 16,
    "twenty": 20,
    "twenty-five": 25,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "eighty": 80,
    "hundred": 100,
    "one hundred": 100,
    "two hundred": 200,
    "five hundred": 500,
    "thousand": 1000,
    "one thousand": 1000,
    "two thousand": 2000,
}
_PARTS = {
    "one-half": 0.5,
    "one half": 0.5,
    "one-third": 1 / 3,
    "one third": 1 / 3,
    "one-fourth": 0.25,
    "one fourth": 0.25,
    "one-quarter": 0.25,
    "one quarter": 0.25,
    "one-fifth": 0.2,
    "one fifth": 0.2,
    "one-tenth": 0.1,
    "one tenth": 0.1,
}


def _alternatives(words: Iterable[str]) -> str:
    # Longest first, so "two thousand" is not read as "two".
    return "|".join(
        re.escape(w).replace(r"\ ", r"\s+") for w in sorted(words, key=len, reverse=True)
    )


_AMOUNT = re.compile(
    # "represented by" arrives glued as "representedby" on Infosys's cover.
    r"represent(?:s|ing|ed\s*by)?\s*(?:the\s+right\s+to\s+receive\s+)?"
    r"(?P<amount>\d[\d,]*(?:\.\d+)?(?:\s*/\s*\d+)?|" + _alternatives([*_WORDS, *_PARTS]) + r")\b"
    r"(?:\s*\(\s*\d[\d,./]*\s*\))?"
    r"(?:\s+of\s+(?:one|an?|1))?"
    r"(?:\s+of\s+(?:our|its|the\s+company'?s))?"
    r"\s+(?:fully\s+paid\s+)?(?:(?:class|series)\s+[a-z0-9]+\s*)?"
    r"(?:ordinary|common|equity|subordinate\s+voting|voting|restricted\s+voting)?\s*"
    r"(?:shares?|stock)\b"
)
#: The number must be per ONE receipt: "each ..." or "one ... share
#: representing". Not "per": every title says "par value ... per share", and
#: PDD passed on that alone before this was narrowed (found 2026-12-22).
#: "Ten ADSs representing one share" is refused. The space after "american"
#: is optional because markup glues the words ("Americandepositary").
_PER_ONE = re.compile(
    r"\beach\b|\b(?:one|1)\s+(?:american\s*)?(?:depositary|depository)\s*(?:share|receipt)"
    # The singular, followed directly by what it represents: "American
    # Depositary Share representing 100 Series B Shares".
    r"|(?:depositary|depository)\s*(?:share|receipt)\s*(?:\(\s*\w+\s*\)\s*)?represent"
)


def _amount(raw: str) -> float | None:
    raw = raw.strip()
    if raw in _PARTS:
        return _PARTS[raw]
    if raw in _WORDS:
        return float(_WORDS[raw])
    if "/" in raw:
        top, _, bottom = raw.partition("/")
        try:
            return float(top.replace(",", "")) / float(bottom)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def shares_per_receipt(title: str) -> float | None:
    """How many of the company's own shares one depositary share stands for.

    ``None`` whenever the title does not say so plainly and once: no number,
    an unreadable one, two that disagree, or a number not tied to one receipt.
    """
    clean = " ".join(title.lower().replace("\u2011", "-").split())
    if not _PER_ONE.search(clean):
        return None
    found = {_amount(m.group("amount")) for m in _AMOUNT.finditer(clean)}
    found.discard(None)
    if len(found) != 1:
        return None
    (value,) = found
    return value if value and value > 0 else None


# -- finding and fetching -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Annual:
    cik: int
    accession: str
    form: str
    filed: dt.date

    @property
    def url(self) -> str:
        return (
            f"https://www.sec.gov/Archives/edgar/data/{self.cik}/"
            f"{self.accession.replace('-', '')}/R1.htm"
        )


def latest_annuals(index_root: Path, ciks: Iterable[int], before: dt.date) -> dict[int, Annual]:
    """Each CIK's latest annual report filed strictly before ``before``, from the
    local full-index. Amendments are skipped: an amended cover is often partial."""
    wanted = set(ciks)
    source = LocalFullIndexSource(index_root)
    end = IndexQuarter(before.year, (before.month - 1) // 3 + 1)
    start = IndexQuarter(before.year - SEARCH_YEARS, 1)
    found: dict[int, Annual] = {}
    for quarter in quarters(start, end):
        path = source.path_for(quarter)
        if not path.exists():
            continue
        parsed = parse_index(path.read_text(encoding="latin-1"), quarter_label=quarter.label)
        for row in parsed.rows:
            if row.cik not in wanted or row.form_type not in ANNUAL_FORMS:
                continue
            if row.filed_at >= before or not row.accession:
                continue
            held = found.get(row.cik)
            if held is None or row.filed_at >= held.filed:
                found[row.cik] = Annual(row.cik, row.accession, row.form_type, row.filed_at)
    return found


class SecRefused(RuntimeError):
    """sec.gov declined to serve us. Stop rather than keep asking."""


@dataclass(slots=True)
class FetchReport:
    wanted: int = 0
    no_annual: int = 0
    already_on_disk: int = 0
    fetched: int = 0
    failed: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def describe(self) -> str:
        return (
            f"{self.wanted:,} companies; {self.no_annual:,} with no annual report in the "
            f"local index; {self.already_on_disk:,} covers already on disk; "
            f"{self.fetched:,} fetched; {len(self.failed):,} not served "
            f"({', '.join(self.failed[:5])}{'...' if len(self.failed) > 5 else ''}). "
            f"{self.seconds:,.0f}s"
        )


def _paths(root: Path, annual: Annual) -> tuple[Path, Path]:
    folder = root / str(annual.cik)
    return folder / f"{annual.accession}_R1.htm", folder / f"{annual.accession}.json"


def fetch_covers(
    annuals: Iterable[Annual],
    covers_root: Path,
    *,
    user_agent: str,
    rate: float = DEFAULT_RATE,
    progress: Callable[[str], None] | None = None,
    opener: Callable[[urllib.request.Request], bytes] | None = None,
) -> FetchReport:
    """Fetch each annual report's rendered cover to ``covers_root``.

    Resumable: a cover already on disk is not asked for again. ``user_agent``
    is required and never logged. A refusal page stops the run.
    """
    if not user_agent.strip():
        raise ValueError("refusing to ask sec.gov without an identifying User-Agent")
    say = progress or (lambda _line: None)
    gate = RateGate(rate)
    started = time.monotonic()
    report = FetchReport()

    def default_open(request: urllib.request.Request) -> bytes:
        with urllib.request.urlopen(request, timeout=60) as response:
            body: bytes = response.read()
            return body

    fetch = opener or default_open
    todo = list(annuals)
    report.wanted = len(todo)
    for n, annual in enumerate(todo, start=1):
        page_path, meta_path = _paths(covers_root, annual)
        if meta_path.exists():
            report.already_on_disk += 1
            continue
        page_path.parent.mkdir(parents=True, exist_ok=True)
        gate.wait()
        request = urllib.request.Request(annual.url, headers={"User-Agent": user_agent})
        status = 200
        try:
            body = fetch(request)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise SecRefused(f"sec.gov answered HTTP {exc.code}") from exc
            status, body = exc.code, b""
        text_body = body.decode("utf-8", errors="replace")
        if any(marker in text_body for marker in _REFUSALS):
            raise SecRefused("sec.gov served its automated-tool refusal page")
        if status == 200:
            page_path.write_bytes(body)
            report.fetched += 1
        else:
            report.failed.append(f"{annual.cik} HTTP {status}")
            if status >= 500:
                continue  # the server's fault: nothing recorded, so a rerun asks again
        meta_path.write_text(
            json.dumps(
                {
                    "cik": annual.cik,
                    "accession": annual.accession,
                    "form": annual.form,
                    "filed": annual.filed.isoformat(),
                    "url": annual.url,
                    "http_status": status,
                    "fetched_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        if n % 100 == 0:
            say(f"  {n:,} of {len(todo):,}")
    report.seconds = time.monotonic() - started
    return report


# -- building the table from what is on disk -------------------------------------------


@dataclass(slots=True)
class CoversBuildReport:
    covers: int = 0
    read: int = 0
    unreadable: int = 0
    classes: int = 0

    def describe(self) -> str:
        return (
            f"{self.covers:,} covers on disk: {self.read:,} read, listing {self.classes:,} "
            f"classes; {self.unreadable:,} not readable as a cover"
        )


def build_covers(session: Session, covers_root: Path) -> CoversBuildReport:
    """Rebuild :data:`TABLE` from every cover under ``covers_root``."""
    by_cik: dict[int, int] = {
        int(cik): int(iid)
        for cik, iid in session.execute(
            text(
                "select value_normalized, issuer_id from issuer_identifiers "
                "where namespace = 'sec_cik'"
            )
        ).all()
    }
    report = CoversBuildReport()
    built_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    rows: list[dict[str, object]] = []
    for meta_path in sorted(covers_root.glob("*/*.json")) if covers_root.is_dir() else []:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        iid = by_cik.get(int(meta["cik"]))
        if iid is None:
            continue
        report.covers += 1
        base = {
            "iid": iid,
            "cik": int(meta["cik"]),
            "acc": meta["accession"],
            "form": meta["form"],
            "filed": meta["filed"],
            "url": meta["url"],
            "fetched_at": meta.get("fetched_at"),
            "built_at": built_at,
        }
        page_path = meta_path.with_name(f"{meta['accession']}_R1.htm")
        status = "read"
        parsed = ParsedCover(None, None, ())
        if meta.get("http_status") != 200 or not page_path.exists():
            status = f"not served (HTTP {meta.get('http_status')})"
        else:
            parsed = parse_cover(page_path.read_text(encoding="utf-8", errors="replace"))
            if (parsed.document_type or "").split("/")[0] != meta["form"].split("/")[0]:
                status = (
                    f"not the cover of the {meta['form']} (document type {parsed.document_type!r})"
                )
            elif not parsed.classes:
                status = "lists no registered class"
        if status != "read":
            report.unreadable += 1
            rows.append(
                {
                    **base,
                    "dt": parsed.document_type,
                    "inc": parsed.incorporation,
                    "title": None,
                    "symbol": None,
                    "status": status,
                }
            )
            continue
        report.read += 1
        report.classes += len(parsed.classes)
        rows.extend(
            {
                **base,
                "dt": parsed.document_type,
                "inc": parsed.incorporation,
                "title": c.title,
                "symbol": c.symbol,
                "status": "read",
            }
            for c in parsed.classes
        )
    session.execute(text(f"drop table if exists {TABLE}"))
    session.execute(text(_CREATE))
    session.execute(text(_INDEX))
    if rows:
        session.execute(
            text(
                f"insert into {TABLE} (issuer_id, cik, accession, form, filed, url, fetched_at, "
                "document_type, incorporation, title, symbol, status, built_at) values (:iid, "
                ":cik, :acc, :form, :filed, :url, :fetched_at, :dt, :inc, :title, :symbol, "
                ":status, :built_at)"
            ),
            rows,
        )
    session.commit()
    return report


def covers_ready(session: Session) -> bool:
    return inspect(session.get_bind()).has_table(TABLE)
