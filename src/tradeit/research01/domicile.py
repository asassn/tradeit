"""Whether a company's filed share count counts the shares that trade here.

**Every figure divided by a share count assumes the count is of the thing whose
price it is divided into.** For a company incorporated abroad that is often
false: what trades in New York is an American depositary share, each standing
for some number of the company's own ordinary shares, and the filings report
the ordinary shares. Measured 2026-12-22 on the industry table:

- Akari Therapeutics (10-K filer, England): 91.6 billion ordinary shares at
  2,000 to a depositary share, so a market value of **$1.05 trillion** -- about
  2,000 times its real size.
- PDD Holdings (20-F, Cayman Islands): 5.69 billion ordinary shares at four to
  a depositary share, so about four times too large -- a figure that looks
  plausible, which is worse.
- Arm (20-F, England): one to one, so correct. The form alone cannot tell.

**Nothing on this machine records how many ordinary shares a depositary share
stands for.** The ratio is printed on the annual report's cover page ("each
representing 2,000 ordinary shares") and in the deposit agreement; the SEC's
financial statement data sets, which are what the corpus reads, carry neither,
and ``dei:EntityPublicFloat`` -- the one dollar figure that could have checked
the product -- is absent from the corpus too.

So the rule fails closed. A share count is used only when the company's latest
annual or quarterly report filed before the day in question is a domestic one
(10-K or 10-Q, not 20-F or 40-F) **and** the most recent report that says
where it is incorporated says the United States. Depositary receipts are a
device for foreign issuers; a company incorporated in Delaware has none. Every
other company gets :func:`doubt_for`'s reason, in words, and its market value,
price to earnings, price to book and free cash flow yield are withheld.

**This withholds correct figures too, and that is the price of not guessing.**
Medtronic (Ireland), Chubb (Switzerland) and Check Point (Israel) list their
own shares directly and their figures were right. Telling them apart from
Akari needs the cover page's security title, which is a fetch from the SEC
this rule deliberately does not make.

Alternatives rejected, recorded so nobody silently reverses them:

- **Hide only 20-F and 40-F filers.** Misses Akari and Zai Lab, which file
  10-Ks as foreign companies that lost their foreign-filer status and kept
  their depositary shares -- a common shape among UK biotechs.
- **A plausibility test** (market value against trading volume, or against
  book value). It would catch Akari's 2,000 and miss PDD's four, and a test
  that catches only the absurd cases makes the remaining wrong ones look
  checked.
- **Hiding every company incorporated abroad by its business address.** The
  address is where the offices are, not where it is incorporated: Royal
  Caribbean is in Miami and incorporated in Liberia, and Logitech's latest
  report leaves incorporation blank while its earlier ones say Switzerland.

**Incorporation comes from the most recent report that states it.** About one
periodic report in ten leaves both fields blank (measured on 2026Q2); an
earlier report that states it is used rather than treating the blank as
domestic. Incorporation changes rarely and on the record -- Medtronic's 2015
move to Ireland is a filing -- so the latest statement before the day is the
point-in-time answer.

The table is :data:`TABLE`, built by ``tradeit corpus build-domicile`` from
``sub.txt`` in every quarterly financial-statement ZIP on disk; values are
stored verbatim.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import time
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import bindparam, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tradeit.research01.covers import TABLE as COVERS_TABLE
from tradeit.research01.covers import is_depositary, shares_per_receipt

__all__ = [
    "PERIODIC_FORMS",
    "TABLE",
    "CoverRow",
    "DomicileBuildReport",
    "Report",
    "ShareBasis",
    "bases_on",
    "basis_for",
    "build_domicile",
    "doubt_for",
    "doubts_on",
    "share_basis",
    "share_count_doubt",
    "splits_for",
]

TABLE = "issuer_report_domicile"

#: Annual and quarterly reports, which are what describe the company as it is.
#: Registration statements describe an offering and are left out.
PERIODIC_FORMS = frozenset(
    {"10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A"}
)
_FOREIGN_FORMS = ("20-F", "40-F")

#: State and territory codes, read only from ``stprinc`` and never against a
#: country code (see :func:`_place`).
_US = frozenset(
    {
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        # The capital and the territories.
        "DC",
        "PR",
        "VI",
        "GU",
        "AS",
        "MP",
    }
)

#: Country codes for the United States and the territories filing as domestic.
_US_COUNTRIES = frozenset({"US", "PR", "VI", "GU", "AS", "MP"})

#: Plain names for the codes that recur; anything else is shown as its code.
_COUNTRY = {
    "AN": "the Netherlands Antilles",
    "AR": "Argentina",
    "AU": "Australia",
    "BM": "Bermuda",
    "BR": "Brazil",
    "BS": "the Bahamas",
    "CA": "Canada",
    "CH": "Switzerland",
    "CL": "Chile",
    "CN": "China",
    "CW": "Curaçao",
    "CY": "Cyprus",
    "DE": "Germany",
    "DK": "Denmark",
    "ES": "Spain",
    "FR": "France",
    "GB": "the United Kingdom",
    "GG": "Guernsey",
    "GR": "Greece",
    "HK": "Hong Kong",
    "IE": "Ireland",
    "IL": "Israel",
    "IM": "the Isle of Man",
    "IN": "India",
    "IT": "Italy",
    "JE": "Jersey",
    "JP": "Japan",
    "KR": "South Korea",
    "KY": "the Cayman Islands",
    "LR": "Liberia",
    "LU": "Luxembourg",
    "MH": "the Marshall Islands",
    "MX": "Mexico",
    "NL": "the Netherlands",
    "NO": "Norway",
    "PA": "Panama",
    "SE": "Sweden",
    "SG": "Singapore",
    "TW": "Taiwan",
    "VG": "the British Virgin Islands",
    "ZA": "South Africa",
}

_CREATE = f"""
create table if not exists {TABLE} (
    issuer_id   integer not null,
    cik         integer not null,
    adsh        text not null,
    form        text not null,
    filed       text not null,
    countryinc  text,
    stprinc     text,
    built_at    text not null
)
"""
_INDEX = f"create index if not exists ix_{TABLE}_issuer on {TABLE} (issuer_id, filed)"


@dataclass(frozen=True, slots=True)
class Report:
    """One periodic report's form, filing date and stated incorporation."""

    form: str
    filed: dt.date
    countryinc: str
    stprinc: str


@dataclass(slots=True)
class DomicileBuildReport:
    """What a build did, measured."""

    archives_read: int = 0
    reports: int = 0
    issuers: int = 0
    doubted_now: int = 0
    empty_archives: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def describe(self) -> str:
        empty = f"; no filings in {', '.join(self.empty_archives)}" if self.empty_archives else ""
        return (
            f"{self.reports:,} annual and quarterly reports from {self.archives_read} "
            f"quarterly archives, for {self.issuers:,} issuers{empty}. "
            f"{self.doubted_now:,} issuers' share counts are withheld as of their "
            f"latest report. {self.seconds:,.0f}s"
        )


# -- the rule -----------------------------------------------------------------


def _place(report: Report) -> str | None:
    """'US', a foreign code, or None when the report does not say."""
    country, state = report.countryinc.strip().upper(), report.stprinc.strip().upper()
    # Country codes are compared with countries only. The two lists share
    # letters -- KY is the Cayman Islands and Kentucky, CA Canada and
    # California, DE Germany and Delaware -- and reading the country against
    # the states made Zai Lab, a Cayman company, American (found 2026-12-22).
    if country in _US_COUNTRIES:
        return "US"
    if country:
        return country
    if state in _US:
        return "US"
    return state or None


def doubt_for(reports: Sequence[Report], on: dt.date) -> str | None:
    """Why a share count cannot be used on ``on``, or ``None`` when it can.

    ``reports`` are one issuer's periodic reports in any order; only those
    filed strictly before ``on`` are read.
    """
    known = sorted((r for r in reports if r.filed < on), key=lambda r: r.filed)
    if not known:
        return (
            "No annual or quarterly report on record says where the company is "
            "incorporated, so its share count cannot be confirmed to count the "
            "shares that trade."
        )
    latest = known[-1]
    if latest.form.upper().startswith(_FOREIGN_FORMS):
        kind = latest.form.split("/")[0]
        return (
            f"It files its annual report on Form {kind}, as a company based abroad. "
            "Shares of such companies often trade here as depositary receipts, each "
            "standing for a number of the company's own shares that nothing here "
            "records, so figures per share cannot be confirmed."
        )
    for report in reversed(known):
        where = _place(report)
        if where is None:
            continue
        if where == "US":
            return None
        country = _COUNTRY.get(where, where)
        return (
            f"It is incorporated in {country}, as its {report.form} of "
            f"{report.filed.day} {report.filed:%B %Y} records. Shares of companies incorporated "
            "abroad often trade here as depositary receipts, each standing for a "
            "number of the company's own shares that nothing here records, so "
            "figures per share cannot be confirmed."
        )
    return (
        "None of its reports says where it is incorporated, so its share count "
        "cannot be confirmed to count the shares that trade."
    )


# -- building -----------------------------------------------------------------


def _read_submissions(path: Path) -> Iterable[dict[str, str]]:
    """``sub.txt`` rows from one quarterly ZIP. An unreadable archive raises:
    reported as "no filings" it would leave a company's last foreign report
    out and read the one before as current."""
    with zipfile.ZipFile(path) as archive, archive.open("sub.txt") as handle:
        yield from csv.DictReader(io.TextIOWrapper(handle, "latin-1"), delimiter="\t")


def build_domicile(
    session: Session,
    fsds_root: Path,
    *,
    progress: Callable[[str], None] | None = None,
) -> DomicileBuildReport:
    """Rebuild :data:`TABLE` from every quarterly archive under ``fsds_root``."""
    say = progress or (lambda _line: None)
    started = time.monotonic()
    report = DomicileBuildReport()
    wanted: dict[int, int] = {
        int(cik): int(iid)
        for cik, iid in session.execute(
            text(
                "select value_normalized, issuer_id from issuer_identifiers "
                "where namespace = 'sec_cik'"
            )
        ).all()
    }
    archives = sorted(fsds_root.glob("*.zip"))
    if not archives:
        raise FileNotFoundError(f"no quarterly archives under {fsds_root}")

    built_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    rows: list[dict[str, object]] = []
    for path in archives:
        before = len(rows)
        for sub in _read_submissions(path):
            form = (sub.get("form") or "").strip()
            if form not in PERIODIC_FORMS:
                continue
            try:
                cik = int(sub.get("cik") or "")
            except ValueError:
                continue
            iid = wanted.get(cik)
            if iid is None:
                continue
            filed = (sub.get("filed") or "").strip()
            if len(filed) != 8:
                continue
            rows.append(
                {
                    "iid": iid,
                    "cik": cik,
                    "adsh": (sub.get("adsh") or "").strip(),
                    "form": form,
                    "filed": f"{filed[:4]}-{filed[4:6]}-{filed[6:]}",
                    "ci": sub.get("countryinc") or "",
                    "si": sub.get("stprinc") or "",
                    "built_at": built_at,
                }
            )
        report.archives_read += 1
        if len(rows) == before:
            report.empty_archives.append(path.stem)
        if report.archives_read % 10 == 0:
            say(f"  {path.stem}: {len(rows):,} reports so far")

    session.execute(text(f"drop table if exists {TABLE}"))
    session.execute(text(_CREATE))
    session.execute(text(_INDEX))
    if rows:
        session.execute(
            text(
                f"insert into {TABLE} (issuer_id, cik, adsh, form, filed, countryinc, "
                "stprinc, built_at) values (:iid, :cik, :adsh, :form, :filed, :ci, :si, "
                ":built_at)"
            ),
            rows,
        )
    session.commit()

    by_issuer: dict[int, list[Report]] = {}
    for r in rows:
        by_issuer.setdefault(int(str(r["iid"])), []).append(
            Report(
                str(r["form"]),
                dt.date.fromisoformat(str(r["filed"])),
                str(r["ci"]),
                str(r["si"]),
            )
        )
    report.reports = len(rows)
    report.issuers = len(by_issuer)
    tomorrow = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1)
    report.doubted_now = sum(1 for found in by_issuer.values() if doubt_for(found, tomorrow))
    report.seconds = time.monotonic() - started
    return report


# -- reading ------------------------------------------------------------------

_NOT_BUILT = (
    "The record of where companies are incorporated has not been built in this "
    "corpus (`tradeit corpus build-domicile`), so no share count can be "
    "confirmed to count the shares that trade."
)


def _ready(session: Session) -> bool:
    return inspect(session.get_bind()).has_table(TABLE)


def _reports(session: Session, issuer_ids: Sequence[int], on: dt.date) -> dict[int, list[Report]]:
    rows = session.execute(
        text(
            f"select issuer_id, form, filed, countryinc, stprinc from {TABLE} "
            "where issuer_id in :ids and filed < :on"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(issuer_ids), "on": on.isoformat()},
    ).all()
    found: dict[int, list[Report]] = {}
    for iid, form, filed, ci, si in rows:
        found.setdefault(int(iid), []).append(
            Report(str(form), dt.date.fromisoformat(str(filed)), str(ci or ""), str(si or ""))
        )
    return found


def doubts_on(session: Session, issuer_ids: Iterable[int], on: dt.date) -> dict[int, str | None]:
    """:func:`doubt_for` for many issuers in one read. Fails closed when the
    table is absent: every issuer is doubted, with the reason saying why."""
    ids = sorted(set(issuer_ids))
    if not ids:
        return {}
    if not _ready(session):
        return dict.fromkeys(ids, _NOT_BUILT)
    found = _reports(session, ids, on)
    return {iid: doubt_for(found.get(iid, []), on) for iid in ids}


def share_count_doubt(session: Session, security_id: int, on: dt.date) -> str | None:
    """:func:`doubt_for` for the issuer of one security."""
    issuer = session.execute(
        text("select issuer_id from securities where security_id = :sid"), {"sid": security_id}
    ).scalar()
    if issuer is None:
        return "The security is not in the corpus, so its share count cannot be confirmed."
    return doubts_on(session, [int(issuer)], on)[int(issuer)]


# -- with the annual report's cover ------------------------------------------------


@dataclass(frozen=True, slots=True)
class CoverRow:
    """One class from the cover of the latest annual report (`research01.covers`)."""

    form: str
    filed: dt.date
    title: str
    symbol: str | None


@dataclass(frozen=True, slots=True)
class ShareBasis:
    """How a security's filed share count relates to what trades.

    ``ratio`` is how many of the company's own shares one traded share stands
    for -- 1 for a company's own stock, 2,000 for Akari's depositary shares --
    or ``None`` when the figures are withheld, and ``doubt`` then says why.
    ``note`` says, for a company the filing summaries alone would withhold,
    what its cover established instead.
    """

    ratio: float | None
    doubt: str | None
    note: str | None = None


_OWN_SHARES = re.compile(r"\b(?:shares?|stock)\b", re.I)
#: Judged by how the title BEGINS: "Units, each consisting of one ordinary
#: share" is a unit, while "Class A ordinary shares included as part of the
#: units" and "Common Shares, including associated preferred share purchase
#: rights" are the company's shares -- a test for the words anywhere in the
#: title rejected both (found 2026-12-22 on blank-check companies' covers).
_NOT_SHARES = re.compile(
    r"\s*(?:redeemable\s+)?(?:warrants?|units?|rights?|notes?|debentures?|preferred|"
    r"preference|depositary|depository)\b",
    re.I,
)


def _own_shares(title: str) -> bool:
    head = re.split(r"[,(;]", title, maxsplit=1)[0]
    return bool(_OWN_SHARES.search(head)) and not _NOT_SHARES.match(title)


def _symbols(raw: str | None) -> set[str]:
    """A cover's symbol cell as comparable symbols: 'BRK.B' and 'BRK-B' alike."""
    if not raw:
        return set()
    parts = re.split(r"[,;/]|\band\b", raw, flags=re.I)
    return {re.sub(r"[^A-Z0-9]", "", part.upper()) for part in parts} - {""}


def _day(day: dt.date) -> str:
    return f"{day.day} {day:%B %Y}"


def basis_for(
    reports: Sequence[Report], cover: Sequence[CoverRow], ticker: str | None, on: dt.date
) -> ShareBasis:
    """:func:`doubt_for`, then -- if it withholds -- what the cover establishes.

    ``cover`` is the classes of one annual report filed before ``on``. A
    company the filing summaries already show to be domestic is used as is;
    for any other the cover must list a class under the security's own
    ``ticker``, and it decides the ratio:

    - a depositary class under the ticker, with a ratio stated plainly, gives
      that ratio -- whatever else the cover lists under the same symbol
      (Akari registers its ordinary shares under AKTX as well);
    - otherwise a class of the company's own shares under the ticker gives 1;
    - anything else keeps the figures withheld.
    """
    doubt = doubt_for(reports, on)
    if doubt is None:
        return ShareBasis(1.0, None)
    known = [c for c in cover if c.filed < on]
    if not known or not ticker:
        return ShareBasis(None, doubt)
    form, filed = known[0].form, known[0].filed
    source = f"the cover of its {form} of {_day(filed)}"
    want = re.sub(r"[^A-Z0-9]", "", ticker.upper())
    mine = [c for c in known if want in _symbols(c.symbol)]
    if not mine:
        return ShareBasis(None, f"{doubt} And {source} lists no class trading as {ticker}.")
    receipts = [c for c in mine if is_depositary(c.title)]
    if receipts:
        ratios = {shares_per_receipt(c.title) for c in receipts}
        if len(ratios) == 1 and None not in ratios:
            (ratio,) = ratios
            assert ratio is not None
            return ShareBasis(
                ratio,
                None,
                f"It trades here as depositary shares, each standing for {ratio:g} of the "
                f"company's own shares, as {source} states. Figures per share use that.",
            )
        return ShareBasis(
            None,
            f"It trades here as depositary shares, and {source} does not say plainly "
            f'how many of the company\'s own shares each stands for ("{receipts[0].title}"), '
            "so figures per share cannot be confirmed.",
        )
    own = [c for c in mine if _own_shares(c.title)]
    if not own:
        return ShareBasis(
            None,
            f'{doubt} And {source} lists {ticker} as "{mine[0].title}", which is not '
            "the company's own shares.",
        )
    return ShareBasis(
        1.0,
        None,
        f'Its own shares trade here directly: {source} lists "{own[0].title}" under {ticker}.',
    )


def _covers(session: Session, issuer_ids: Sequence[int], on: dt.date) -> dict[int, list[CoverRow]]:
    """The classes on each issuer's latest readable cover filed before ``on``."""
    if not inspect(session.get_bind()).has_table(COVERS_TABLE):
        return {}
    rows = session.execute(
        text(
            f"select issuer_id, accession, form, filed, title, symbol from {COVERS_TABLE} "
            "where issuer_id in :ids and filed < :on and status = 'read' "
            "order by issuer_id, filed desc, accession desc"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(issuer_ids), "on": on.isoformat()},
    ).all()
    found: dict[int, list[CoverRow]] = {}
    chosen: dict[int, str] = {}
    for iid, accession, form, filed, title, symbol in rows:
        iid = int(iid)
        if chosen.setdefault(iid, str(accession)) != str(accession):
            continue  # an older cover of the same issuer
        found.setdefault(iid, []).append(
            CoverRow(str(form), dt.date.fromisoformat(str(filed)), str(title), symbol)
        )
    return found


def _tickers(session: Session, security_ids: Sequence[int], on: dt.date) -> dict[int, str]:
    """Each security's ticker in force on ``on``."""
    try:
        rows = session.execute(
            text(
                "select security_id, ticker from v_security_tickers "
                "where security_id in :ids and first_day <= :on "
                "and (last_day is null or last_day >= :on)"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": list(security_ids), "on": on.isoformat()},
        ).all()
    except OperationalError:
        return {}
    return {int(sid): str(ticker) for sid, ticker in rows}


def bases_on(
    session: Session, securities: Iterable[tuple[int, int]], on: dt.date
) -> dict[int, ShareBasis]:
    """:func:`basis_for` for many ``(security_id, issuer_id)`` pairs, by security."""
    pairs = sorted(set(securities))
    if not pairs:
        return {}
    issuers = sorted({iid for _, iid in pairs})
    if not _ready(session):
        return {sid: ShareBasis(None, _NOT_BUILT) for sid, _ in pairs}
    reports = _reports(session, issuers, on)
    covers = _covers(session, issuers, on)
    tickers = _tickers(session, [sid for sid, _ in pairs], on)
    return {
        sid: basis_for(reports.get(iid, []), covers.get(iid, []), tickers.get(sid), on)
        for sid, iid in pairs
    }


def share_basis(session: Session, security_id: int, on: dt.date) -> ShareBasis:
    """:func:`basis_for` for one security."""
    issuer = session.execute(
        text("select issuer_id from securities where security_id = :sid"), {"sid": security_id}
    ).scalar()
    if issuer is None:
        return ShareBasis(
            None, "The security is not in the corpus, so its share count cannot be confirmed."
        )
    return bases_on(session, [(security_id, int(issuer))], on)[security_id]


def splits_for(session: Session, security_id: int) -> tuple[tuple[dt.date, float], ...]:
    """The security's recorded splits as (ex-date, ratio), one per ex-date."""
    rows = session.execute(
        text(
            "select ex_date, max(ratio) from security_corporate_action_facts "
            "where security_id = :sid and action_type = 'split' and ratio is not null "
            "group by ex_date order by ex_date"
        ),
        {"sid": security_id},
    ).all()
    return tuple(
        (ex if isinstance(ex, dt.date) else dt.date.fromisoformat(str(ex)[:10]), float(ratio))
        for ex, ratio in rows
    )
