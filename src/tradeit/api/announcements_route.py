"""What companies have announced to the SEC, in words, for Today and the stock page.

Reads what `tradeit.forward.announcements` recorded. It asks nobody anything:
opening a page never sends a request off this machine.

**The words are the form's, not the filing's.** An 8-K declares item numbers,
and each number is a *kind* of event: 5.02 covers a chief executive leaving, a
director joining and a change in someone's pay, and the number does not say
which. So the wording names the kind and the link goes to the company's own
document. Rejected: summarising the document, which needs either a reader that
can be wrong about what a company said or a paid model; a wrong sentence about a
holding is worse than one more tap.

**No colour, no direction, no effect.** Nothing here says an announcement is
good or bad, and nothing that trades reads it. Each payload says so.

**Silence is qualified.** "Nothing announced" is returned only for a company
the SEC answered about; one it did not is named in ``unchecked``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from tradeit.core.enums import KnowledgeTimeSource
from tradeit.forward.announcements import CheckStatus
from tradeit.storage.tables import AnnouncementCheck, CompanyAnnouncement

__all__ = ["ITEM_WORDS", "RECENT_DAYS", "book_announcements", "says", "stock_announcements"]

#: How far back Today looks. The stock page shows everything recorded.
RECENT_DAYS = 7
#: The job asks every night, so a second night without an answer is a fault.
STALE_AFTER = dt.timedelta(hours=48)

NOTE = "Read from the companies' own filings. No portfolio buys or sells on it."
NOT_SORTED = "A foreign company's report. The SEC does not sort these by kind."

#: Form 8-K's items since August 2004, in the order a holder would want them:
#: what can end the investment first, housekeeping last. The order decides which
#: leads when a filing declares several. It is not a score and is not shown.
ITEM_WORDS: dict[str, str] = {
    "1.03": "Bankruptcy or receivership",
    "4.02": "Past financial statements should no longer be relied on",
    "3.01": "A notice about its stock exchange listing",
    "5.01": "Control of the company changed",
    "2.01": "Completed the purchase or sale of a significant business or assets",
    "2.04": "An event that can make a debt due early",
    "2.06": "A significant write-down",
    "1.05": "A significant cybersecurity incident",
    "4.01": "A change of auditor",
    "2.02": "Financial results",
    "5.02": "A change among directors or top executives, or in their pay",
    "1.01": "A major agreement, such as a merger or a loan",
    "1.02": "The end of a major agreement",
    "2.05": "Restructuring or closure costs",
    "2.03": "A significant new debt",
    "3.03": "A change to shareholders' rights",
    "3.02": "A private sale of shares",
    "8.01": "Other news the company chose to report",
    "7.01": "Information shared with investors",
    "5.03": "A change to its bylaws or financial year",
    "5.07": "Results of a shareholder vote",
    "5.08": "Shareholder nominations for directors",
    "5.06": "It is no longer a shell company",
    "5.05": "A change to its code of ethics",
    "5.04": "A pause on trading in an employee share plan",
    "1.04": "A mine safety report",
    "9.01": "Documents only",
}
_ORDER = {item: rank for rank, item in enumerate(ITEM_WORDS)}


def says(items: str | None) -> list[str]:
    """The kinds of event a filing declares, the weightiest first.

    ``9.01`` is the list of attachments, present on nearly every 8-K, and is
    said only when it is all there is. An item this table does not know is named
    by number: dropping it would show the filing as less than it declares.
    """
    if not items:
        return [NOT_SORTED]
    declared = list(dict.fromkeys(i.strip() for i in items.split(",") if i.strip()))
    told = [i for i in declared if i != "9.01"] or declared
    told.sort(key=lambda i: _ORDER.get(i, -1))
    return [ITEM_WORDS.get(i, f"An item TradeIt has no words for ({i})") for i in told]


def _link(row: CompanyAnnouncement) -> str:
    folder = (
        f"https://www.sec.gov/Archives/edgar/data/{row.sec_cik}/{row.accession.replace('-', '')}/"
    )
    return folder + (row.document or "")


def _row(row: CompanyAnnouncement) -> dict[str, Any]:
    return {
        "instrument_id": int(row.instrument_id),
        "says": says(row.items),
        "amends": row.form_type.endswith("/A"),
        "form_type": row.form_type,
        "items": row.items,
        "public_at": row.public_at.isoformat(),
        "first_seen_at": row.first_seen_at.isoformat(),
        # True when only the day is known: an evening filing, released next day.
        "time_estimated": row.public_at_source != str(KnowledgeTimeSource.REPORTED),
        "url": _link(row),
    }


def _unavailable(why: str) -> dict[str, Any]:
    return {"available": False, "note": why}


def _problem(forward: Session | None) -> str | None:
    """Why nothing can be said at all, or ``None``."""
    if forward is None:
        return "The nightly record is not attached, so announcements cannot be read."
    if not inspect(forward.connection()).has_table(AnnouncementCheck.__tablename__):
        return "The nightly run has not asked the SEC yet."
    return None


def _latest(forward: Session, ids: Sequence[int]) -> dict[int, AnnouncementCheck]:
    """The newest check of each stock, whatever became of it."""
    newest = (
        select(AnnouncementCheck.instrument_id, func.max(AnnouncementCheck.asked_at).label("at"))
        .where(AnnouncementCheck.instrument_id.in_(ids))
        .group_by(AnnouncementCheck.instrument_id)
        .subquery()
    )
    rows = forward.execute(
        select(AnnouncementCheck).join(
            newest,
            (AnnouncementCheck.instrument_id == newest.c.instrument_id)
            & (AnnouncementCheck.asked_at == newest.c.at),
        )
    ).scalars()
    return {int(row.instrument_id): row for row in rows if row.instrument_id is not None}


def _answered(check: AnnouncementCheck | None, now: dt.datetime) -> bool:
    return (
        check is not None and check.status == CheckStatus.OK and now - check.asked_at <= STALE_AFTER
    )


def book_announcements(
    forward: Session | None, stocks: Mapping[int, str], *, now: dt.datetime | None = None
) -> dict[str, Any]:
    """The past week's announcements from the stocks one book holds or is buying.

    ``stocks`` maps each security id to the ticker the screen shows. Asked per
    book and never across them: a stock two horizons hold is two positions.
    """
    why = _problem(forward)
    if why is not None or forward is None:
        return _unavailable(why or "")
    moment = now or dt.datetime.now(dt.UTC)
    ids = sorted(stocks)
    checks = _latest(forward, ids)
    rows = (
        forward.execute(
            select(CompanyAnnouncement)
            .where(
                CompanyAnnouncement.instrument_id.in_(ids),
                CompanyAnnouncement.public_at >= moment - dt.timedelta(days=RECENT_DAYS),
            )
            .order_by(CompanyAnnouncement.public_at.desc(), CompanyAnnouncement.id)
        )
        .scalars()
        .all()
    )
    answered = [i for i in ids if _answered(checks.get(i), moment)]
    return {
        "available": True,
        "days": RECENT_DAYS,
        "stocks": len(ids),
        "answered": len(answered),
        "checked_at": max((c.asked_at for c in checks.values()), default=None),
        "unchecked": [stocks[i] for i in ids if i not in answered],
        "items": [{**_row(r), "reference": stocks[int(r.instrument_id)]} for r in rows],
        "note": NOTE,
    }


def stock_announcements(
    forward: Session | None, security_id: int, *, now: dt.datetime | None = None
) -> dict[str, Any]:
    """Everything recorded for one stock, newest first."""
    why = _problem(forward)
    if why is not None or forward is None:
        return _unavailable(why or "")
    moment = now or dt.datetime.now(dt.UTC)
    check = _latest(forward, [security_id]).get(security_id)
    if check is None:
        watched = forward.execute(
            select(func.count(func.distinct(AnnouncementCheck.symbol)))
        ).scalar_one()
        return {
            "available": True,
            "watched": False,
            "watched_stocks": int(watched),
            "items": [],
            "note": NOTE,
        }
    rows = (
        forward.execute(
            select(CompanyAnnouncement)
            .where(CompanyAnnouncement.instrument_id == security_id)
            .order_by(CompanyAnnouncement.public_at.desc(), CompanyAnnouncement.id)
        )
        .scalars()
        .all()
    )
    # The first day any answer spoke for. Each night's window starts a day
    # later than the last, and what an earlier one found is still held.
    covers = forward.execute(
        select(func.min(AnnouncementCheck.covers_from)).where(
            AnnouncementCheck.instrument_id == security_id
        )
    ).scalar_one()
    return {
        "available": True,
        "watched": True,
        "answered": _answered(check, moment),
        "checked_at": check.asked_at,
        "covers_from": covers,
        "items": [_row(r) for r in rows],
        "note": NOTE,
    }
