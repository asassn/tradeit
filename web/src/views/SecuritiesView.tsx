import { useState } from "react";
import { useParams } from "react-router-dom";
import {
  Caution,
  Provenance,
  Unresolved,
} from "@/components/Absence";
import { StockNews } from "@/components/Announcements";
import { Figure, formatFigure } from "@/components/Figure";
import { Age, sessionsOld } from "@/components/Freshness";
import {
  Card,
  Empty,
  PageHeader,
  Pill,
  Spinner,
  Stat,
  StatRow,
  TableScroller,
} from "@/components/Primitives";
import { YieldChart } from "@/components/YieldChart";
import { ApiError, getValuation } from "@/lib/api";
import { FilingsTab } from "./FilingsTab";
import { FundamentalsTab } from "./FundamentalsTab";
import { IndustryTab } from "./IndustryTab";
import { OverviewTab } from "./OverviewTab";
import { StockContext } from "./StockContext";
import { StocksHome } from "./StocksHome";
import { ProvenanceTab } from "./ProvenanceTab";
import "./SecuritiesView.css";
import { useAsync } from "@/lib/useAsync";

const title = (s: string) =>
  s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

/**
 * One security.
 *
 * **No verdict is rendered, by decision rather than omission** (ADR-0036).
 * A multiple has no absolute meaning without growth and risk; valuation is
 * horizon-dependent, so one label across three horizons would be the
 * universal buy/sell number the architecture exists to prevent; and none of
 * the four fundamental signals measured on this corpus has passed.
 *
 * What the reader gets instead is four facts with their arithmetic attached,
 * and the refusals shown beside the results rather than filtered out — "this
 * company loses money" is more useful than a blank, and it is the *reason*
 * the number is absent.
 */
type Tab =
  | "overview"
  | "valuation"
  | "industry"
  | "fundamentals"
  | "filings"
  | "provenance";

/**
 * A refusal reason with the filing's field names in words. The reasons quote
 * XBRL tags ("no CommonStockSharesOutstanding balance was usable"), which are
 * exact and unreadable; the exact form stays one click away.
 */
function plainReason(reason: string): string {
  return reason.replace(/\b(?:[A-Z][a-z]+){3,}\b/g, (tag) =>
    tag.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase(),
  );
}

export function SecuritiesView() {
  const { securityId } = useParams();
  const [tab, setTab] = useState<Tab>("overview");
  const { data, error, loading } = useAsync(
    () =>
      securityId ? getValuation(securityId) : Promise.resolve(null),
    [securityId],
  );

  if (!securityId) return <StocksHome />;

  if (loading) return <Spinner />;
  if (error) {
    return (
      <Unresolved
        what="This security"
        reason={
          error instanceof ApiError && error.status === 501
            ? "Valuation reads the research corpus, which is a different database from the decision record. Start the dashboard with --corpus to enable it."
            : error.message
        }
      />
    );
  }
  if (!data) return <Empty>Nothing to show.</Empty>;

  const who = data.identity;
  const rank = data.fcf_yield_rank;
  const size = data.fcf_yield_history_size ?? 0;
  const history = data.fcf_yield_history ?? [];

  // Higher yield is cheaper — the opposite of a multiple — so the sentence
  // says which way round it is. A reader who takes it for a multiple inverts
  // the conclusion.
  let context = "No history to compare against.";
  if (rank !== null && rank !== undefined && size > 0) {
    const pct = Math.round(rank * 100);
    const since = history[0]?.session.slice(0, 4) ?? "";
    context =
      pct === 0
        ? `The lowest yield — the most expensive — of ${size} observations since ${since}.`
        : pct === 100
          ? `The highest yield — the cheapest — of ${size} observations since ${since}.`
          : `Cheaper than ${pct}% of its own ${size} observations since ${since}.`;
  }

  // **The newest price the system holds goes in the heading.** The corpus
  // ends where its last load ended; the nightly capture runs to last night.
  // The valuation keeps its own price below, because every multiple on the
  // tab was computed from it.
  const capture = data.latest_capture ?? null;
  const newer =
    capture !== null && data.price !== undefined && capture.session > data.price.session;
  const shown = !data.available ? null : newer ? capture : (data.price ?? null);

  const decline = data.quality?.find((q) => q.name === "free_cash_flow_declining");
  const mid = data.implied_growth?.[Math.floor((data.implied_growth.length ?? 1) / 2)];

  return (
    <>
      <PageHeader
        title={who ? who.ticker : `Security ${data.security_id}`}
        subtitle={
          <>
            {who ? who.name : "No ticker recorded for this security"}{" "}
            {/* A delisted security shown under a ticker somebody else trades
                today would be the splice this corpus exists to prevent,
                arriving as a page heading. */}
            {who && !who.is_current && (
              <Pill tone="warning">
                last held {who.last_day?.slice(0, 4)}
              </Pill>
            )}
            {/* The name filings and news from years ago will use, so a reader
                holding one can tell it is the same company. */}
            {who?.earlier_name && (
              <span className="page-head__note">Earlier filed as {who.earlier_name}</span>
            )}
          </>
        }
        aside={
          shown ? (
            <>
              <div style={{ font: "600 24px/1.2 var(--font)", letterSpacing: "-0.02em" }}>
                <Figure value={shown.close} kind="money" />
              </div>
              {/* The date, and how old it is, every time: a price with only a
                  date is read as today's. */}
              <div style={{ color: "var(--ink-3)", font: "var(--t-caption)" }}>
                {newer ? "last captured close · " : "close · "}
                {shown.session} <Age sessions={shown.sessions_behind} />
              </div>
            </>
          ) : undefined
        }
      />

      <StockContext securityId={securityId} />

      <StockNews securityId={securityId} />

      <nav className="tabs" role="tablist">
        {(
          ["overview", "valuation", "industry", "fundamentals", "filings", "provenance"] as const
        ).map(
          (name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={tab === name}
            className={`tabs__tab${tab === name ? " is-on" : ""}`}
            onClick={() => setTab(name)}
          >
            {name === "overview"
              ? "Overview"
              : name === "valuation"
                ? "Valuation"
                : name === "industry"
                  ? "Industry"
                  : name === "fundamentals"
                  ? "Fundamentals"
                  : name === "filings"
                    ? "Filings"
                    : "Provenance"}
          </button>
        ))}
      </nav>

      {tab === "overview" && <OverviewTab securityId={securityId} />}

      {tab === "industry" && <IndustryTab securityId={securityId} />}

      {tab === "fundamentals" && <FundamentalsTab securityId={securityId} />}

      {tab === "filings" && <FilingsTab securityId={securityId} />}

      {tab === "provenance" && <ProvenanceTab securityId={securityId} />}

      {tab === "valuation" && !data.available && (
        <Unresolved what="Valuation" reason={data.note ?? "No data."} />
      )}

      {tab === "valuation" && data.available && (
        <>
          {data.price && (data.price.sessions_behind ?? 0) > 0 && (
            <Caution title={`These figures use the ${data.price.session} close`}>
              {formatFigure(data.price.close, "money")} on {data.price.session},{" "}
              {sessionsOld(data.price.sessions_behind ?? 0)}: the research corpus
              ends there.
              {newer && capture
                ? ` The latest captured close is ${formatFigure(capture.close, "money")} on ${capture.session}; the multiples here were computed at the earlier price.`
                : ""}
            </Caution>
          )}
          {data.fcf_yield !== null && data.fcf_yield !== undefined && (
            <Card>
              <div className="hero">
                <div>
                  <div className="hero__cap">Free cash flow yield</div>
                  <div className="hero__big num">
                    {formatFigure(data.fcf_yield, "percent")}
                  </div>
                  <p className="hero__ctx">{context}</p>
                </div>
                <YieldChart
                  series={history}
                  current={data.fcf_yield}
                  asOf={data.price?.session ?? data.as_of ?? null}
                />
              </div>
            </Card>
          )}

          <StatRow>
            {data.enterprise_value && (
              <Stat
                label="Enterprise value"
                value={<Figure value={data.enterprise_value.value} kind="money" />}
                context={
                  <>
                    {formatFigure(data.enterprise_value.market_cap, "money")} equity
                    {" · "}
                    {formatFigure(data.enterprise_value.debt, "money")} debt
                    {" · "}
                    {formatFigure(data.enterprise_value.cash, "money")} cash
                  </>
                }
              />
            )}
            {data.free_cash_flow && (
              <Stat
                label="Free cash flow"
                value={<Figure value={data.free_cash_flow.value} kind="money" />}
                tone={decline ? "warning" : "neutral"}
                context={
                  decline
                    ? "Falling over three years"
                    : `Fiscal year to ${data.free_cash_flow.fiscal_year_end}`
                }
              />
            )}
            {mid && (
              <Stat
                label="Implied growth"
                value={formatFigure(mid.growth, "percent", 1)}
                context={`Perpetually, at a ${formatFigure(mid.discount_rate, "percent", 0)} required return`}
              />
            )}
            {(data.multiples ?? []).map((m) => (
              <Stat
                key={m.basis}
                label={title(m.basis)}
                value={<Figure value={m.value} kind="multiple" />}
                context={
                  m.rank === null || m.rank === undefined
                    ? "No history"
                    : `Dearer than ${Math.round(m.rank * 100)}% of its own ${m.history_size} observations`
                }
              />
            ))}
          </StatRow>

          {(data.quality ?? []).map((q) => (
            <Caution key={q.name} title={title(q.name)}>
              {q.detail}
            </Caution>
          ))}

          {data.enterprise_value?.debt_may_be_understated && (
            <Caution title="Debt may be understated">
              {data.enterprise_value.debt_may_be_understated}
            </Caution>
          )}

          {/* Refusals beside the results, never filtered out -- but as one
              list in words, not one warning card per figure. KMB showed four
              stacked "not computed" cards naming XBRL tags. */}
          {/* Said once: the same reason blanks the market value and every
              figure per share, and four copies of it read as four problems. */}
          {data.share_count_doubt && (
            <Caution title="Market value and figures per share left out">
              {data.share_count_doubt}
            </Caution>
          )}
          {data.share_count_note && (
            <Caution title="How its shares are counted">{data.share_count_note}</Caution>
          )}

          {(data.unresolved ?? []).length > 0 && (
            <Card title="Not computed" count={data.unresolved!.length}>
              <ul className="val__gaps">
                {data.unresolved!.map((u) => (
                  <li key={u.basis}>
                    <strong>{title(u.basis)}</strong>:{" "}
                    {u.reason === data.share_count_doubt
                      ? "its share count cannot be confirmed, as explained above."
                      : plainReason(u.reason)}
                  </li>
                ))}
              </ul>
              <details className="val__gaps-raw">
                <summary>As the filings name it</summary>
                <ul>
                  {data.unresolved!.map((u) => (
                    <li key={u.basis}>
                      {title(u.basis)}: {u.reason}
                    </li>
                  ))}
                </ul>
              </details>
            </Card>
          )}

          {(data.implied_growth?.length ?? 0) > 1 && (
            <Card title="What this price is paying for" flush>
              <TableScroller>
                <table>
                  <thead>
                    <tr>
                      <th>Required return</th>
                      <th className="r">Implied growth, perpetually</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.implied_growth!.map((g) => (
                      <tr key={g.discount_rate}>
                        <td>{formatFigure(g.discount_rate, "percent", 0)}</td>
                        <td className="r">
                          <Figure value={g.growth} kind="percent" precision={1} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroller>
            </Card>
          )}

          <Provenance lines={data.explanations ?? []} />
          <Provenance
            lines={data.caveats ?? []}
            summary="What this does not account for"
          />
        </>
      )}
    </>
  );
}
