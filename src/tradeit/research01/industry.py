"""Each stock beside the other companies in its industry.

**The question it answers.** The stock page already says how a company is
valued against *its own* history. It could not say how it stands against the
companies that do the same thing, which is the comparison most people make
first: is this one cheap for a drug maker, has it fallen while its industry
rose, is it growing faster or slower than the rest. This module answers that
from the corpus, and only that. **It gives no verdict**, for the reasons
ADR-0036 records for valuation: a multiple means nothing without growth and
risk, an industry can be cheap together, and no fundamental signal measured on
this corpus has passed. A position among peers is a fact to read.

What an industry is
-------------------
**The SEC's code, read from the company's own filings.** Each issuer's latest
``issuer_sic_observations`` row at or before the comparison date, so a company
reclassified in 2015 is compared with the industry it was in at the date, not
with today's. The name shown is the SEC's published title for the code
(:mod:`tradeit.edgar.sic_titles`), never a home-made one.

**Widened only as far as needed, and the screen says how far.** Peers are the
companies with the same four-digit code. Where fewer than :data:`MIN_PEERS`
remain, the group widens to the same first three digits, then the first two.
It never widens to the SIC *division*: "Manufacturing" runs from drug makers
to aircraft builders, and a comparison across it would describe nothing.
Rejected for that reason. A group still short at two digits is shown with its
real count and marked as thin rather than padded.

**One company is one peer.** Where an issuer has two listed share classes the
larger by market value stands for it, and the stock's own other classes are
never its peers: comparing a company with itself flatters every measure toward
the middle.

What is compared, and why it is prepared in advance
---------------------------------------------------
Price change over three and twelve months, on the split-adjusted series that
backtests read (:func:`tradeit.research01.series.price_series`), dividends not
included; size as market value; free cash flow yield on enterprise value,
price to earnings and price to book, computed by :mod:`tradeit.valuation` with
every refusal it makes (negative earnings, unresolved debt) carried as a blank
rather than a number; and revenue growth between the two latest fiscal years,
first-filed, with the ASC 606 renaming coalesced the way the Fundamentals tab
does.

**Measured 2026-12-21: one company's valuation takes 0.2 to 1.3 seconds** to
compute from the corpus, and an industry can hold hundreds. So the figures are
computed once per stock into :data:`TABLE`, the way
:mod:`tradeit.research01.readmodel` prepares the listing, and a page reads one
industry's rows in a single query. Rejected: computing on request, which would
make the busiest industries the slowest pages.

**Everything is as of one date, and it is the corpus's last full day of
prices**, not today. The corpus is loaded in batches; between loads the
comparison is as old as the load, and every payload states the date so a
screen cannot present it as current.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tradeit.edgar.sic import division_of
from tradeit.edgar.sic_titles import SIC_LIST_RETRIEVED, SIC_LIST_URL, title_of
from tradeit.research01.domicile import bases_on, splits_for
from tradeit.research01.fundamental_signals import ANNUAL_FRESH_DAYS, Fact, FundamentalHistory
from tradeit.research01.names import name_sql, names_ready

__all__ = [
    "MEASURES",
    "MIN_PEERS",
    "TABLE",
    "Figures",
    "IndustryBuildReport",
    "build_industry",
    "figures_for",
    "holdings_by_industry",
    "industry_comparison",
    "industry_of",
    "revenue_growth",
]

#: The prepared table. Prefixed like the corpus's other derived conveniences.
TABLE = "security_industry_summary"

#: Fewest other companies a group needs before it is used without widening.
#: A display judgement about when a median says something, not a threshold
#: anything trades on. Five keeps the median from being one company's figure.
MIN_PEERS = 5

#: Companies listed by name beside the stock, largest first. The measures use
#: every peer; this only bounds the table a phone has to show.
PEER_LIST = 12

#: Calendar distances for the price changes, and how far the nearest session
#: may sit from each. A stock with no print within a week of the date has no
#: change over that span rather than one measured from somewhere else.
SPANS: tuple[tuple[str, int], ...] = (("change_3m", 91), ("change_12m", 365))
SESSION_SLACK_DAYS = 7

#: Revenue under the tags it has been filed as, newest first. The same list
#: the Fundamentals tab uses; ASC 606 renamed the line in 2018.
REVENUE_TAGS: tuple[str, ...] = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
)

#: A prior fiscal year is matched to the latest within this many days of a
#: year earlier; a company that changed its year end has no growth figure.
PRIOR_YEAR_SLACK_DAYS = 20


@dataclass(frozen=True, slots=True)
class Measure:
    """One compared figure, and how to read its direction."""

    key: str
    label: str
    #: What a higher value means, said plainly. Never "better".
    higher_means: str


MEASURES: tuple[Measure, ...] = (
    Measure("change_3m", "Price change, 3 months", "rose more"),
    Measure("change_12m", "Price change, 12 months", "rose more"),
    Measure("revenue_growth", "Revenue growth, latest year", "grew faster"),
    Measure("fcf_yield", "Free cash flow yield", "cheaper on cash flow"),
    Measure("price_to_earnings", "Price to earnings", "more expensive on earnings"),
    Measure("price_to_book", "Price to book", "more expensive on book value"),
    Measure("market_cap", "Market value", "larger"),
)

_COLUMNS = (
    "security_id",
    "issuer_id",
    "sic_code",
    "sic_observed_on",
    "as_of",
    "close",
    *(m.key for m in MEASURES),
    "share_count_doubt",
    "share_count_note",
    "built_at",
)

_CREATE = f"""
create table if not exists {TABLE} (
    security_id        integer primary key,
    issuer_id          integer not null,
    sic_code           integer,
    sic_observed_on    text,
    as_of              text not null,
    close              real,
    change_3m          real,
    change_12m         real,
    revenue_growth     real,
    fcf_yield          real,
    price_to_earnings  real,
    price_to_book      real,
    market_cap         real,
    share_count_doubt  text,
    share_count_note   text,
    built_at           text not null
)
"""


# -- the figures for one stock ---------------------------------------------


@dataclass(frozen=True, slots=True)
class Figures:
    """What one stock measured on the comparison date. ``None`` is refused."""

    close: float | None
    change_3m: float | None
    change_12m: float | None
    revenue_growth: float | None
    fcf_yield: float | None
    price_to_earnings: float | None
    price_to_book: float | None
    market_cap: float | None


def _close_near(
    bars: Sequence[tuple[dt.date, float]], target: dt.date
) -> tuple[dt.date, float] | None:
    """The last bar at or before ``target``, if it is within the slack."""
    best: tuple[dt.date, float] | None = None
    for bar in bars:
        if bar[0] <= target:
            best = bar
        else:
            break
    if best is None or (target - best[0]).days > SESSION_SLACK_DAYS:
        return None
    return best


def revenue_growth(history: FundamentalHistory, on: dt.date) -> float | None:
    """Latest fiscal year's revenue over the year before's, minus one.

    Each fiscal year takes the first tag in :data:`REVENUE_TAGS` it was filed
    under, so a company that switched tags in 2018 is not read as one whose
    revenue started or stopped. The latest year must be fresh by the same rule
    every annual signal here uses; a prior year that is not about a year
    earlier, or a revenue at or below zero, gives no figure.
    """
    by_year: dict[dt.date, Fact] = {}
    for tag in REVENUE_TAGS:
        for fact in history.annuals_known_by(tag, on):
            by_year.setdefault(fact.period_end, fact)
    if not by_year:
        return None
    latest = by_year[max(by_year)]
    if (on - latest.known).days > ANNUAL_FRESH_DAYS:
        return None
    target = latest.period_end - dt.timedelta(days=365)
    prior = min(
        (f for end, f in by_year.items() if end < latest.period_end),
        key=lambda f: abs((f.period_end - target).days),
        default=None,
    )
    if prior is None or abs((prior.period_end - target).days) > PRIOR_YEAR_SLACK_DAYS:
        return None
    if prior.value <= 0 or latest.value <= 0:
        return None
    return latest.value / prior.value - 1.0


def figures_for(
    adjusted: Sequence[tuple[dt.date, float]],
    raw_close: float | None,
    history: FundamentalHistory,
    as_of: dt.date,
) -> Figures:
    """One stock's figures on ``as_of``, from its bars and filed facts.

    ``adjusted`` is the split-adjusted series in date order, ending on
    ``as_of`` for a stock that printed that day; ``raw_close`` is the print a
    trader saw, which is what a multiple divides, since the filings it is
    divided by are in the share count of their own time.
    """
    # Imported here so this module's table and comparison can be read without
    # the valuation package, which the API imports lazily as well.
    from tradeit.valuation.cashflow import EnterpriseValue, enterprise_value
    from tradeit.valuation.multiples import (
        Multiple,
        PriceBar,
        price_to_book,
        price_to_earnings,
    )
    from tradeit.valuation.panel import _yield_on

    changes: dict[str, float | None] = {}
    last = adjusted[-1] if adjusted and adjusted[-1][0] == as_of else None
    for key, days in SPANS:
        then = _close_near(adjusted, as_of - dt.timedelta(days=days))
        changes[key] = (
            None if last is None or then is None or then[1] <= 0 else last[1] / then[1] - 1.0
        )

    pe = pb = fcf = cap = None
    if raw_close is not None and raw_close > 0:
        price = PriceBar(session_date=as_of, close=raw_close)
        earnings = price_to_earnings(price, history, as_of)
        book = price_to_book(price, history, as_of)
        pe = earnings.value if isinstance(earnings, Multiple) else None
        pb = book.value if isinstance(book, Multiple) else None
        fcf = _yield_on(price, history, as_of)
        whole = enterprise_value(price, history, as_of)
        cap = whole.market_cap if isinstance(whole, EnterpriseValue) else None
        if cap is None:
            from tradeit.valuation.multiples import shares_outstanding

            shares = shares_outstanding(history, as_of)
            cap = None if shares is None else raw_close * shares.value

    return Figures(
        close=raw_close,
        change_3m=changes["change_3m"],
        change_12m=changes["change_12m"],
        revenue_growth=revenue_growth(history, as_of),
        fcf_yield=fcf,
        price_to_earnings=pe,
        price_to_book=pb,
        market_cap=cap,
    )


# -- building the table ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IndustryBuildReport:
    """What a build did, measured."""

    as_of: dt.date
    securities: int
    with_industry: int
    built_at: dt.datetime
    seconds: float
    #: Stocks whose figures per share were withheld (`research01.domicile`).
    shares_withheld: int = 0
    #: Stocks the filing summaries would withhold and a cover page resolved.
    shares_restored: int = 0

    def describe(self) -> str:
        return (
            f"{self.securities:,} stocks priced on {self.as_of} prepared in "
            f"{self.seconds:,.0f}s, {self.with_industry:,} with an industry code; "
            f"{self.shares_withheld:,} with figures per share withheld because the "
            f"share count may not count the shares that trade, and "
            f"{self.shares_restored:,} resolved by an annual report's cover; "
            f"built {self.built_at.isoformat()}"
        )


def industry_of(
    session: Session, issuer_ids: Iterable[int], on: dt.date
) -> dict[int, tuple[int, dt.date]]:
    """Each issuer's SIC code in force on ``on``, with the filing date that stated it.

    The latest observation at or before the date, per the data dictionary's
    query. Issuers with none are absent from the result, which is the answer.
    """
    ids = sorted(set(issuer_ids))
    if not ids:
        return {}
    rows = session.execute(
        text(
            "select issuer_id, sic_code, observed_on from issuer_sic_observations "
            "where issuer_id in :ids and observed_on <= :on "
            "order by issuer_id, observed_on, knowledge_time"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids, "on": on.isoformat()},
    ).all()
    found: dict[int, tuple[int, dt.date]] = {}
    for issuer, code, observed in rows:
        day = observed if isinstance(observed, dt.date) else dt.date.fromisoformat(str(observed))
        found[int(issuer)] = (int(code), day)  # later rows overwrite earlier
    return found


#: Loads one security's (split-adjusted bars, raw close on as_of, history).
Loader = Callable[
    [Session, int, dt.date], tuple[list[tuple[dt.date, float]], float | None, FundamentalHistory]
]


_CALENDAR: list[Any] = []


def _load(
    session: Session, security_id: int, as_of: dt.date
) -> tuple[list[tuple[dt.date, float]], float | None, FundamentalHistory]:
    """The corpus read for one stock, through the readers every backtest uses.

    **The exchange calendar is built once and kept.** ``price_series`` builds
    one per call when not handed it, and measured 2026-12-21 that was 9.6 of
    the 9.6 seconds one stock took -- a build over 5,749 stocks would have run
    fifteen hours to read a calendar that never changes.
    """
    from tradeit.api.valuation_route import WANTED_METRICS
    from tradeit.core.calendar import TradingCalendar
    from tradeit.research01.fundamental_signals import first_filed
    from tradeit.research01.series import price_series

    if not _CALENDAR:
        _CALENDAR.append(TradingCalendar())
    bars = price_series(
        session,
        security_id,
        as_of=dt.datetime.now(dt.UTC),
        start=as_of - dt.timedelta(days=365 + 2 * SESSION_SLACK_DAYS),
        end=as_of,
        calendar=_CALENDAR[0],
    )
    adjusted = [(b.session_date, float(b.close)) for b in bars]
    raw_close = float(bars[-1].raw_close) if bars and bars[-1].session_date == as_of else None
    rows = session.execute(
        text(
            "select metric, period_end, coalesce(duration_qtrs, 0) as dur, value, "
            "date(knowledge_time) as known from security_fundamental_facts "
            "where security_id = :sid and value is not null and metric in :metrics "
            # Dollars and share counts only: PDD files each figure in yuan and,
            # for the latest year, in dollars too, and reading both mixes them.
            "and unit in ('USD', 'shares')"
        ).bindparams(bindparam("metrics", expanding=True)),
        {"sid": security_id, "metrics": [*WANTED_METRICS, *REVENUE_TAGS]},
    ).all()
    history = FundamentalHistory(
        first_filed(
            (
                str(metric),
                end if isinstance(end, dt.date) else dt.date.fromisoformat(str(end)),
                int(dur),
                float(value),
                known if isinstance(known, dt.date) else dt.date.fromisoformat(str(known)),
            )
            for metric, end, dur, value, known in rows
        )
    )
    history.splits = splits_for(session, security_id)
    return adjusted, raw_close, history


def build_industry(
    session: Session,
    *,
    progress: Callable[[str], None] | None = None,
    loader: Loader = _load,
    limit: int | None = None,
) -> IndustryBuildReport:
    """Prepare every stock priced on the corpus's last day, whole.

    Reads the population from ``security_summary`` (``tradeit corpus
    build-summary``), which already knows each security's last session; a
    corpus without it is refused rather than scanned. Rebuilt whole, like the
    summary, so the table never mixes two dates. ``limit`` is for measuring a
    build's speed on a few stocks before committing to all of them.

    **The date is the day most stocks' prices end, not the latest one.**
    Measured 2026-12-21: 5,749 series end on 2026-09-04 and two on 2026-09-14
    (a gold miner and a blank-check company with stray later bars). Taking the
    latest date compared those two with nobody. The day the most series end is
    the day the load ended for the market as a whole.
    """
    say = progress or (lambda _: None)
    started = dt.datetime.now(dt.UTC)
    try:
        last = session.execute(
            text(
                "select last_session from security_summary where last_session is not null "
                "group by last_session order by count(*) desc, last_session desc limit 1"
            )
        ).scalar()
    except OperationalError as missing:
        raise RuntimeError(
            "the corpus has no security_summary; run `tradeit corpus build-summary` first"
        ) from missing
    if last is None:
        raise RuntimeError("security_summary is empty; run `tradeit corpus build-summary`")
    as_of = last if isinstance(last, dt.date) else dt.date.fromisoformat(str(last))

    population = [
        (int(sid), int(issuer))
        for sid, issuer in session.execute(
            text(
                "select m.security_id, s.issuer_id from security_summary m "
                "join securities s on s.security_id = m.security_id "
                "where m.last_session = :d and s.security_type = 'common_stock' "
                "order by m.security_id"
            ),
            {"d": as_of.isoformat()},
        ).all()
    ]
    if limit is not None:
        population = population[:limit]
    codes = industry_of(session, (issuer for _, issuer in population), as_of)
    # Fails closed: without the domicile table every stock is doubted, and the
    # report's count says so rather than the build quietly using every count.
    bases = bases_on(session, population, as_of)
    say(f"{len(population):,} stocks priced on {as_of}; {len(codes):,} issuers with a code")

    session.execute(text(f"drop table if exists {TABLE}"))
    session.execute(text(_CREATE))
    insert = text(
        f"insert into {TABLE} ({', '.join(_COLUMNS)}) "
        f"values ({', '.join(':' + c for c in _COLUMNS)})"
    )
    for done, (sid, issuer) in enumerate(population, start=1):
        adjusted, raw_close, history = loader(session, sid, as_of)
        basis = bases[sid]
        history.share_count_doubt = basis.doubt
        history.share_ratio = basis.ratio or 1.0
        got = figures_for(adjusted, raw_close, history, as_of)
        code = codes.get(issuer)
        session.execute(
            insert,
            {
                "security_id": sid,
                "issuer_id": issuer,
                "sic_code": None if code is None else code[0],
                "sic_observed_on": None if code is None else code[1].isoformat(),
                "as_of": as_of.isoformat(),
                "close": got.close,
                **{m.key: getattr(got, m.key) for m in MEASURES},
                "share_count_doubt": history.share_count_doubt,
                "share_count_note": basis.note,
                "built_at": started.isoformat(),
            },
        )
        if done % 250 == 0:
            session.commit()
            say(f"  {done:,} of {len(population):,}")
    session.commit()
    return IndustryBuildReport(
        as_of=as_of,
        securities=len(population),
        with_industry=sum(1 for _, issuer in population if issuer in codes),
        shares_withheld=sum(1 for sid, _ in population if bases[sid].doubt),
        shares_restored=sum(1 for sid, _ in population if bases[sid].note),
        built_at=started,
        seconds=(dt.datetime.now(dt.UTC) - started).total_seconds(),
    )


# -- reading one industry ---------------------------------------------------


def _group(code: int, digits: int) -> tuple[int, int]:
    """The inclusive code range sharing ``code``'s first ``digits`` digits."""
    width = 10 ** (4 - digits)
    low = code // width * width
    return low, low + width - 1


def _label(code: int, digits: int) -> str:
    """How the group is named, from the SEC's own titles."""
    if digits == 4:
        return title_of(code) or f"SIC {code}"
    low, high = _group(code, digits)
    named = title_of(low)
    return named if named is not None else f"SIC codes {low} to {high}"


def _position(value: float, others: Sequence[float]) -> dict[str, Any]:
    below = sum(1 for o in others if o < value)
    above = sum(1 for o in others if o > value)
    return {"below": below, "above": above, "level": len(others) - below - above}


def industry_comparison(session: Session, security_id: int) -> dict[str, Any]:
    """One stock beside its industry, as JSON. Reads :data:`TABLE` only."""
    try:
        rows = session.execute(text(f"select {', '.join(_COLUMNS)} from {TABLE}")).mappings().all()
    except OperationalError:
        return {
            "security_id": security_id,
            "available": False,
            "note": (
                "the industry comparison has not been prepared for this corpus; "
                "run `tradeit corpus build-industry`"
            ),
        }
    by_id = {int(r["security_id"]): dict(r) for r in rows}
    me = by_id.get(security_id)
    if me is None:
        as_of = rows[0]["as_of"] if rows else None
        return {
            "security_id": security_id,
            "available": False,
            "as_of": as_of,
            "note": (
                f"this stock did not trade on {as_of}, the last day the corpus holds "
                "prices for every stock, so it has nothing to be compared on"
            ),
        }
    base = {
        "security_id": security_id,
        "as_of": me["as_of"],
        "built_at": me["built_at"],
        "source": {
            "list": "SEC Standard Industrial Classification code list",
            "url": SIC_LIST_URL,
            "retrieved": SIC_LIST_RETRIEVED,
        },
    }
    code = me["sic_code"]
    if code is None:
        return {
            **base,
            "available": False,
            "note": "no industry code is on record for this company in any filing checked",
        }
    code = int(code)

    # One company, one peer: the largest share class of each other issuer.
    def candidates(digits: int) -> list[dict[str, Any]]:
        low, high = _group(code, digits)
        best: dict[int, dict[str, Any]] = {}
        for row in by_id.values():
            if row["issuer_id"] == me["issuer_id"] or row["sic_code"] is None:
                continue
            if not low <= int(row["sic_code"]) <= high:
                continue
            held = best.get(row["issuer_id"])
            if held is None or (row["market_cap"] or 0) > (held["market_cap"] or 0):
                best[row["issuer_id"]] = row
        return list(best.values())

    digits, peers = 4, candidates(4)
    for wider in (3, 2):
        if len(peers) >= MIN_PEERS:
            break
        digits, peers = wider, candidates(wider)

    names = _names(session, [int(p["security_id"]) for p in peers] + [security_id])
    measures = []
    for m in MEASURES:
        mine = me[m.key]
        others = [float(p[m.key]) for p in peers if p[m.key] is not None]
        measures.append(
            {
                "key": m.key,
                "label": m.label,
                "higher_means": m.higher_means,
                "value": mine,
                "peers_with_value": len(others),
                "median": statistics.median(others) if others else None,
                "position": None if mine is None or not others else _position(float(mine), others),
            }
        )
    listed = sorted(peers, key=lambda p: -(p["market_cap"] or -1.0))[:PEER_LIST]
    in_group: dict[int, int] = {}
    for p in peers:
        in_group[int(p["sic_code"])] = in_group.get(int(p["sic_code"]), 0) + 1

    def row_out(r: dict[str, Any]) -> dict[str, Any]:
        ident = names.get(int(r["security_id"]), {})
        return {
            "security_id": int(r["security_id"]),
            "ticker": ident.get("ticker"),
            "name": ident.get("name"),
            "sic_code": int(r["sic_code"]),
            **{m.key: r[m.key] for m in MEASURES},
        }

    withheld = sum(1 for p in peers if p["share_count_doubt"])
    withheld_note = (
        [
            f"{withheld} of the {len(peers)} other companies are incorporated "
            "abroad or file as foreign companies. Their market value and "
            "figures per share are left blank, because their stock often "
            "trades here as depositary receipts and the share count they "
            "file may not count what trades -- so they are also missing "
            "from the list of the largest."
        ]
        if withheld
        else []
    )

    return {
        **base,
        "available": True,
        "stock": row_out(me),
        # Why this stock's market value and figures per share are blank, when
        # they are for that reason; shown once rather than as four blanks.
        "share_count_doubt": me["share_count_doubt"],
        # What the cover established for a company the summaries alone would
        # withhold -- the ratio used, or that its own shares trade.
        "share_count_note": me["share_count_note"],
        "industry": {
            "code": code,
            "title": title_of(code),
            "division": division_of(code),
            "observed_on": me["sic_observed_on"],
        },
        "group": {
            "digits": digits,
            "label": _label(code, digits),
            "widened": digits < 4,
            "thin": len(peers) < MIN_PEERS,
            "companies": len(peers),
            "codes": [
                {"code": c, "title": title_of(c), "companies": n}
                for c, n in sorted(in_group.items(), key=lambda kv: -kv[1])
            ],
        },
        "measures": measures,
        "peers": [row_out(p) for p in listed],
        "caveats": [
            f"As of {me['as_of']}, the last day the corpus holds prices for every "
            "stock. Prices since then are not in this comparison.",
            "Price changes are split-adjusted and leave dividends out.",
            "A blank is a figure the filings could not support -- losses make "
            "price to earnings meaningless, and debt the filings do not state "
            "leaves the cash flow yield unresolved -- not a zero.",
            *withheld_note,
            "No verdict is drawn. An industry can be cheap or expensive together, "
            "and no measure here has been shown to predict returns on this corpus.",
        ],
    }


def _names(session: Session, ids: list[int]) -> dict[int, dict[str, str | None]]:
    """Ticker and company name from the listing summary, one query.

    The name is the one the company files under now where it is known: every
    peer traded on the comparison date (`research01.names`).
    """
    if not ids:
        return {}
    ready = names_ready(session)
    name = name_sql(ready, "sx.issuer_id", "null", "ss.issuer_name")
    join = "join securities sx on sx.security_id = ss.security_id" if ready else ""
    rows = session.execute(
        text(
            f"select ss.security_id, ss.ticker, {name} from security_summary ss {join} "
            "where ss.security_id in :ids"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    ).all()
    return {int(s): {"ticker": t, "name": n} for s, t, n in rows}


# -- a portfolio's holdings by industry -------------------------------------


def holdings_by_industry(
    corpus: Session | None,
    holdings: Sequence[dict[str, Any]],
    equity: float | None,
    on: dt.date,
) -> dict[str, Any]:
    """A book's open holdings grouped by broad sector, each with its industry.

    **Grouped by SIC division because that is what the risk check measures**:
    the swing book's sector limit and the risk snapshot's ``sector_exposure``
    both read the division, so a screen grouping any other way would show a
    concentration the book's own rules do not see. The finer industry is shown
    on each holding, since a division as wide as Manufacturing hides whether
    seven holdings are seven drug makers or seven different trades.

    Each industry is the one in force on ``on``, the book's last close. A
    holding with no price that day has no share rather than its cost, the same
    rule the holdings list applies.
    """
    if corpus is None:
        return {
            "available": False,
            "note": "no corpus is attached, so the companies' industry codes cannot be read",
        }
    ids = [int(h["instrument_id"]) for h in holdings]
    issuers = (
        {
            int(sid): int(issuer)
            for sid, issuer in corpus.execute(
                text(
                    "select security_id, issuer_id from securities where security_id in :ids"
                ).bindparams(bindparam("ids", expanding=True)),
                {"ids": ids},
            ).all()
        }
        if ids
        else {}
    )
    codes = industry_of(corpus, issuers.values(), on)
    groups: dict[str | None, list[dict[str, Any]]] = {}
    for h in holdings:
        issuer = issuers.get(int(h["instrument_id"]))
        code = None if issuer is None else codes.get(issuer, (None, None))[0]
        value = h.get("market_value")
        share = (
            float(value) / equity
            if value is not None and equity is not None and equity > 0
            else None
        )
        division = None if code is None else division_of(code)
        groups.setdefault(division, []).append(
            {
                "instrument_id": int(h["instrument_id"]),
                "reference": h.get("reference"),
                "sic_code": code,
                "industry": title_of(code),
                "share": share,
            }
        )

    def total(rows: list[dict[str, Any]]) -> float | None:
        shares = [r["share"] for r in rows]
        return None if any(s is None for s in shares) else sum(shares)

    divisions: list[dict[str, Any]] = [
        {
            "division": name,
            "share": total(rows),
            "holdings": sorted(rows, key=lambda r: -(r["share"] or 0.0)),
        }
        for name, rows in groups.items()
    ]
    divisions.sort(key=lambda d: (d["division"] is None, -(d["share"] or 0.0)))
    return {
        "available": True,
        "as_of": on.isoformat(),
        "divisions": divisions,
        "source": {
            "list": "SEC Standard Industrial Classification code list",
            "url": SIC_LIST_URL,
            "retrieved": SIC_LIST_RETRIEVED,
        },
    }
