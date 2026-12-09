import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, PageHeader } from "@/components/Primitives";
import {
  ApiError,
  getOpportunities,
  getPaper,
  searchSecurities,
  type SearchHit,
} from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import "./StocksHome.css";

/**
 * **Stocks, before a stock is chosen.**
 *
 * Until 2026-12-08 this page said "41,698 securities, 20,124 ticker
 * intervals" and "Press ⌘K": database counts and a keyboard shortcut, with
 * nothing to click (docs/UI_OVERHAUL_2026-12-08.md). It now offers what a
 * reader arriving here wants: a search field, the stocks the portfolio holds,
 * and the ones nearest a buy signal -- each one click from its page.
 *
 * Both lists are read from the paper book's own record, the same payloads
 * Today and Opportunities show, so neither can disagree with those screens.
 */
export function StocksHome() {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);

  useEffect(() => {
    const q = query.trim();
    if (q.length === 0) {
      setHits(null);
      setSearchError(null);
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      searchSecurities(q)
        .then((r) => {
          if (!live) return;
          setHits(r.results);
          setSearchError(null);
        })
        .catch((e: unknown) => {
          if (!live) return;
          setHits(null);
          setSearchError(
            e instanceof ApiError && e.status === 503
              ? "No price history is attached, so stocks cannot be searched."
              : "The search did not answer.",
          );
        });
    }, 150);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [query]);

  const paper = useAsync(getPaper, []);
  const opps = useAsync(() => getOpportunities(), []);
  const holdings = paper.data?.portfolios.flatMap((b) => b.holdings ?? []) ?? [];
  const book = opps.data?.portfolios[0];
  const nearest =
    book && book.observed
      ? book.rows
          .filter((r) => r.group === "signalled" || r.group === "below")
          .sort((a, b) => (b.gap ?? -Infinity) - (a.gap ?? -Infinity))
          .slice(0, 8)
      : [];

  return (
    <>
      <PageHeader
        title="Stocks"
        subtitle="Look up any US company: its price history, what each horizon makes of it, its valuation, fundamentals and filings."
      />

      <label className="stocks__search">
        <span className="sr-only">Search by ticker or company name</span>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by ticker or company name, e.g. CSL or Carlisle"
          autoComplete="off"
          spellCheck={false}
        />
      </label>

      {searchError && <p className="stocks__note">{searchError}</p>}
      {hits !== null && (
        <Card title={hits.length ? "Matches" : "No match"} count={hits.length || undefined}>
          {hits.length === 0 ? (
            <p className="stocks__note">No ticker or company name matches “{query.trim()}”.</p>
          ) : (
            <ul className="stocks__list">
              {hits.map((h) => (
                <li key={h.security_id}>
                  <Link to={`/securities/${h.security_id}`} className="stocks__row">
                    <span className="stocks__ticker">{h.ticker}</span>
                    <span className="stocks__name">{h.name}</span>
                    <span className="stocks__meta">
                      {h.is_current ? "trading" : `last traded ${h.last_day ?? "—"}`}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {hits === null && (
        <div className="stocks__grid">
          <Card title="In the portfolio" count={holdings.length}>
            {holdings.length === 0 ? (
              <p className="stocks__note">
                {paper.loading ? "Reading the portfolio" : "The portfolio holds nothing right now."}
              </p>
            ) : (
              <ul className="stocks__list">
                {holdings.map((h) => (
                  <li key={h.instrument_id}>
                    <Link to={`/securities/${h.instrument_id}`} className="stocks__row">
                      <span className="stocks__ticker">{h.reference}</span>
                      <span className="stocks__meta">
                        held since {h.opened_on}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card
            title="Nearest a buy signal"
            action={
              <Link className="stocks__more" to="/opportunities">
                All of them
              </Link>
            }
          >
            {nearest.length === 0 ? (
              <p className="stocks__note">
                {opps.loading ? "Reading the rule's last close" : "Nothing recorded yet."}
              </p>
            ) : (
              <ul className="stocks__list">
                {nearest.map((r) => (
                  <li key={r.instrument_id}>
                    <Link to={`/securities/${r.instrument_id}`} className="stocks__row">
                      <span className="stocks__ticker">{r.ticker ?? `#${r.instrument_id}`}</span>
                      <span className="stocks__meta">
                        {r.group === "signalled"
                          ? "signalled at the last close"
                          : r.gap !== null
                            ? `${Math.abs(r.gap * 100).toFixed(1)}% below its signal`
                            : "below its signal"}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
