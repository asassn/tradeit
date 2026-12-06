"""Ticker changes after the corpus ends, read from the registrant's own filing.

Written for MGPI -> CASK (2026-11-02), the first rename the forward capture met.
The capture kept asking the vendor for ``MGPI``, received nothing after
2026-11-10, and the paper book refused the stock as having no bars -- because
nothing told either of them that ``CASK`` is the same security.

**Why this lives in the forward layer and not in ``research-01``.** The corpus
ends 2026-09-04; the rename happened after it. It was first written into the
corpus's ``symbol_aliases`` (MGPI closed at 2026-11-02, CASK opened there) and
reverted the same hour, on measurement: ``research01.series.adjudicated_window``
reads every ticker interval of a security as an *independent claim about one
symbol* and keeps their intersection, so two consecutive tickers left security
2955 an empty window -- **no history at all** -- and a closed interval is what
the exit readers take for the end of a security's life. The corpus has never
modelled a mid-life ticker change (2955 would have been the only security with
two ticker values), and teaching it to is a change to the survivorship readers
that a forward rename does not justify.

So a rename is an extra ``TickerAlias`` handed to the two forward resolvers --
``scripts/forward_capture.py`` (which ticker to ask the vendor for) and
``tradeit.decide.resolve_universe`` (which security a ticker means for the
paper book) -- and the corpus is left exactly as it was.

**Each rename is checked against the corpus before it is used, and refused
rather than guessed.** A wrong rename splices two companies:

* the security must belong to the issuer whose CIK the filing was filed under;
* the old ticker must mean that security on the day before the change;
* no other security may hold the new ticker on or after the change;
* the quoted filing text must name both tickers;
* the entry must record the owner's approval, because it changes which company
  a ticker means.

A refused rename is reported and skipped, never fatal: the nightly capture must
not lose a day of every other symbol over one bad entry.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from tradeit.forward.identity import TickerAlias

__all__ = [
    "EVIDENCE",
    "TickerChange",
    "TickerChangeRefused",
    "admitted_renames",
    "load_changes",
]

#: The one place renames are declared. Each entry quotes its filing verbatim.
EVIDENCE = Path(__file__).resolve().parents[3] / "docs" / "research" / "ticker_changes.json"


class TickerChangeRefused(ValueError):
    """The evidence or the corpus does not admit this rename as stated."""


@dataclass(frozen=True, slots=True)
class TickerChange:
    cik: str
    security_id: int
    old_ticker: str
    new_ticker: str
    effective: dt.date
    accession: str
    quote: str

    def alias(self) -> TickerAlias:
        return TickerAlias(
            ticker=self.new_ticker,
            security_id=self.security_id,
            valid_from=self.effective,
            valid_to=None,
        )


def load_changes(path: Path = EVIDENCE) -> tuple[TickerChange, ...]:
    """Every declared rename. Raises on an entry that is not fit to use at all."""
    if not path.exists():
        return ()
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for entry in raw["changes"]:
        old, new = entry["old_ticker"], entry["new_ticker"]
        if not str(entry.get("approved", "")).strip():
            raise TickerChangeRefused(
                f"{old} -> {new}: no recorded approval; a rename changes which company "
                "a ticker means"
            )
        if old not in entry["quote"] or new not in entry["quote"]:
            raise TickerChangeRefused(f"{old} -> {new}: the quote does not name both tickers")
        out.append(
            TickerChange(
                cik=str(int(entry["cik"])),
                security_id=int(entry["security_id"]),
                old_ticker=old,
                new_ticker=new,
                effective=dt.date.fromisoformat(entry["effective"]),
                accession=entry["accession"],
                quote=entry["quote"],
            )
        )
    return tuple(out)


_CIKS = text(
    "select i.value_normalized from securities s "
    "join issuer_identifiers i on i.issuer_id = s.issuer_id "
    "where s.security_id = :sid and i.namespace = 'sec_cik'"
)
_HOLDERS = text(
    "select alias_value, security_id, valid_from, valid_to from symbol_aliases "
    "where alias_kind = 'ticker' and alias_value in :t"
)


def _date(raw: object) -> dt.date | None:
    """SQLite returns a DATE column as a string; Postgres returns a date."""
    if raw is None or isinstance(raw, dt.date):
        return raw
    return dt.date.fromisoformat(str(raw)[:10])


def _refusal(corpus: Session, change: TickerChange) -> str | None:
    ciks = {str(row[0]) for row in corpus.execute(_CIKS, {"sid": change.security_id}).all()}
    if change.cik not in ciks:
        return (
            f"security {change.security_id} does not belong to CIK {change.cik} "
            f"(the corpus gives it {sorted(ciks) or 'none'}); the filing is someone else's"
        )
    rows = corpus.execute(
        _HOLDERS.bindparams(
            bindparam("t", value=[change.old_ticker, change.new_ticker], expanding=True)
        )
    ).all()
    aliases = [
        TickerAlias(
            ticker=str(r[0]),
            security_id=int(r[1]),
            valid_from=_date(r[2]) or dt.date.min,
            valid_to=_date(r[3]),
        )
        for r in rows
    ]
    day_before = change.effective - dt.timedelta(days=1)
    before = {
        a.security_id for a in aliases if a.ticker == change.old_ticker and a.holds_on(day_before)
    }
    if before != {change.security_id}:
        return (
            f"{change.old_ticker} did not mean security {change.security_id} alone on "
            f"{day_before} (the corpus says {sorted(before) or 'nobody'})"
        )
    others = sorted(
        {
            a.security_id
            for a in aliases
            if a.ticker == change.new_ticker
            and a.security_id != change.security_id
            and (a.valid_to is None or a.valid_to > change.effective)
        }
    )
    if others:
        return (
            f"{change.new_ticker} is held on or after {change.effective} by security "
            f"{', '.join(map(str, others))}; using it would make the ticker ambiguous"
        )
    return None


def admitted_renames(
    corpus: Session, changes: Iterable[TickerChange]
) -> tuple[tuple[TickerAlias, ...], dict[str, str]]:
    """``(aliases to add, refused)`` -- ``refused`` maps ``OLD->NEW`` to the reason."""
    admitted: list[TickerAlias] = []
    refused: dict[str, str] = {}
    for change in changes:
        why = _refusal(corpus, change)
        if why is None:
            admitted.append(change.alias())
        else:
            refused[f"{change.old_ticker}->{change.new_ticker}"] = why
    return tuple(admitted), refused
