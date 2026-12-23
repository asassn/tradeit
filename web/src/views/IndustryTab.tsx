import { Link } from "react-router-dom";
import { Caution, Unresolved } from "@/components/Absence";
import { type FigureKind, formatFigure } from "@/components/Figure";
import { Card, Empty, Spinner, TableScroller } from "@/components/Primitives";
import {
  ApiError,
  getIndustry,
  type IndustryMeasure,
  type IndustryMeasureKey,
  type IndustryRow,
} from "@/lib/api";
import { plainDay } from "@/lib/dates";
import { industryName } from "@/lib/plain";
import { useAsync } from "@/lib/useAsync";
import "./IndustryTab.css";

/**
 * One stock beside the other companies in its SEC industry.
 *
 * **No verdict, by the same decision as valuation** (ADR-0036): an industry
 * can be cheap or expensive together, and no measure here has been shown to
 * predict returns on this corpus. Each measure says where the stock sits in
 * the group and what a higher figure *means* ("rose more", "more expensive on
 * earnings"), never which end is better.
 *
 * The track under each measure is a rank, not a scale: the marker sits at
 * the stock's place in the line-up from lowest to highest, and the middle
 * tick is the median company. A rank survives the one stock whose price
 * multiplied tenfold, which would flatten every other company against one
 * edge of a scale.
 */

const KIND: Record<IndustryMeasureKey, { kind: FigureKind; precision?: number }> = {
  change_3m: { kind: "percent", precision: 1 },
  change_12m: { kind: "percent", precision: 1 },
  revenue_growth: { kind: "percent", precision: 1 },
  fcf_yield: { kind: "percent", precision: 1 },
  price_to_earnings: { kind: "multiple" },
  price_to_book: { kind: "multiple" },
  market_cap: { kind: "money" },
};

const show = (key: IndustryMeasureKey, value: number | null | undefined) =>
  formatFigure(value, KIND[key].kind, KIND[key].precision);

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** "Rose more than 34 of 120", with ties said rather than split. */
function standing(m: IndustryMeasure): string {
  if (m.peers_with_value === 0) return "No other company in the group has this figure.";
  if (m.value === null || m.position === null) {
    return `Not available for this company. ${m.peers_with_value} in the group have it.`;
  }
  const { below, level } = m.position;
  const n = m.peers_with_value;
  const tied = level > 0 ? `, level with ${level}` : "";
  return `${capital(m.higher_means)} than ${below} of ${n}${tied}.`;
}

function Track({ m }: { m: IndustryMeasure }) {
  if (m.position === null || m.peers_with_value === 0) {
    return <div className="ind__track ind__track--empty" aria-hidden="true" />;
  }
  const { below, level } = m.position;
  const at = (below + level / 2) / m.peers_with_value;
  return (
    <div
      className="ind__track"
      role="img"
      aria-label={`Placed ${Math.round(at * 100)}% of the way from the lowest to the highest in its group`}
    >
      <span className="ind__median" />
      <span className="ind__mark" style={{ left: `${at * 100}%` }} />
    </div>
  );
}

function PeerRow({ row, self }: { row: IndustryRow; self?: boolean }) {
  return (
    <tr className={self ? "ind__self" : undefined}>
      <td className="ind__who">
        {self ? (
          <strong>{row.ticker ?? `#${row.security_id}`}</strong>
        ) : (
          <Link to={`/securities/${row.security_id}`}>{row.ticker ?? `#${row.security_id}`}</Link>
        )}
        <span className="ind__name">{row.name ?? ""}</span>
      </td>
      {(["market_cap", "change_12m", "revenue_growth", "price_to_earnings", "fcf_yield"] as const).map(
        (key) => (
          <td key={key} className={`r${row[key] === null ? " ind__absent" : ""}`}>
            {show(key, row[key])}
          </td>
        ),
      )}
    </tr>
  );
}

export function IndustryTab({ securityId }: { securityId: string }) {
  const { data, error, loading } = useAsync(() => getIndustry(securityId), [securityId]);

  if (loading) return <Spinner />;
  if (error) {
    return (
      <Unresolved
        what="The industry comparison"
        reason={
          error instanceof ApiError && error.status === 501
            ? "It reads the research corpus, a different database from the decision record. Start the dashboard with --corpus."
            : error.message
        }
      />
    );
  }
  if (!data) return <Empty>Nothing to show.</Empty>;
  if (!data.available || !data.group || !data.industry || !data.stock) {
    return <Unresolved what="The industry comparison" reason={data.note ?? "No data."} />;
  }

  const { group, industry, stock } = data;
  const own = industryName(industry.title, industry.code);
  const others = group.companies;
  const asOf = data.as_of ? plainDay(data.as_of) : "the corpus's last day";

  return (
    <>
      <Card title="Its industry">
        <div className="ind__head">
          <p className="ind__industry">{own}</p>
          <p className="ind__lede">
            {group.widened ? (
              <>
                Too few companies share its exact code, so it is compared with the wider group,{" "}
                <strong>{industryName(group.label)}</strong>: {others} other{" "}
                {others === 1 ? "company" : "companies"}.
              </>
            ) : (
              <>
                Compared with the {others} other {others === 1 ? "company" : "companies"} the SEC
                classes under the same code.
              </>
            )}{" "}
            {group.thin && "That is too few for the middle of the group to say much. "}
            Prices as of {asOf}, the last day the corpus holds every stock's price.
          </p>
          {group.widened && group.codes.length > 1 && (
            <ul className="ind__codes">
              {group.codes.map((c) => (
                <li key={c.code}>
                  {industryName(c.title, c.code)} <span className="ind__count">{c.companies}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>

      {data.share_count_doubt && (
        <Caution title="Market value and figures per share left out">
          Its market value, price to earnings, price to book and cash flow yield are blank.{" "}
          {data.share_count_doubt}
        </Caution>
      )}
      {data.share_count_note && (
        <Caution title="How its shares are counted">{data.share_count_note}</Caution>
      )}

      <Card title="Where it stands in the group">
        <ul className="ind__measures">
          {(data.measures ?? []).map((m) => (
            <li key={m.key} className="ind__measure">
              <div className="ind__row">
                <span className="ind__label">{m.label}</span>
                <span className={`ind__value${m.value === null ? " ind__absent" : ""}`}>
                  {show(m.key, m.value)}
                </span>
              </div>
              <Track m={m} />
              <div className="ind__ends" aria-hidden="true">
                <span>lowest</span>
                <span>middle company {show(m.key, m.median)}</span>
                <span>highest</span>
              </div>
              <p className="ind__standing">{standing(m)}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Largest companies in the group" count={others}>
        <TableScroller>
          <table className="ind__peers">
            <thead>
              <tr>
                <th>Company</th>
                <th className="r">Market value</th>
                <th className="r">12 months</th>
                <th className="r">Revenue growth</th>
                <th className="r">Price to earnings</th>
                <th className="r">Cash flow yield</th>
              </tr>
            </thead>
            <tbody>
              <PeerRow row={stock} self />
              {(data.peers ?? []).map((p) => (
                <PeerRow key={p.security_id} row={p} />
              ))}
            </tbody>
          </table>
        </TableScroller>
      </Card>

      <ul className="ind__notes">
        {(data.caveats ?? []).map((c) => (
          <li key={c}>{c}</li>
        ))}
        {data.source && (
          <li>
            Industry codes are the ones the companies' own filings state. Names are from the{" "}
            <a href={data.source.url} target="_blank" rel="noreferrer">
              SEC's code list
            </a>
            , read {plainDay(data.source.retrieved)}.
          </li>
        )}
      </ul>
    </>
  );
}
