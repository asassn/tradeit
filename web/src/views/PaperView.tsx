import type { ReactNode } from "react";
import { Caution, Provenance, Unresolved } from "@/components/Absence";
import { Figure, formatFigure } from "@/components/Figure";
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
import { getPaper, type PaperBook, type PaperOrder } from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import "./PaperView.css";

/**
 * **The paper book, as the nightly run left it.** The home screen.
 *
 * "Today's plan" answers what a *declared* portfolio would do. This shows the
 * portfolio the system actually *recorded* — what it holds, the orders still
 * waiting to fill, what it has bought and sold, and its equity since it began.
 *
 * **What it refused sits beside what it bought.** A page of purchases alone
 * looks the same whether the limits work or not, so every candidate the run
 * turned down is listed with the stage that refused it and every reason. A
 * book never recorded at a close says so instead of showing zeros, and a book
 * written before refusals were journalled says they were *not recorded*,
 * which is a different fact from *none*.
 */
export function PaperView() {
  const { data, error, loading } = useAsync(getPaper, []);

  if (loading) return <Spinner label="Reading the paper book" />;
  if (error) {
    return (
      <>
        <PageHeader title="Paper book" subtitle="What the paper portfolio holds and has done" />
        <Unresolved what="The paper book" reason={error.message} />
      </>
    );
  }
  if (!data || data.portfolios.length === 0) {
    return (
      <>
        <PageHeader title="Paper book" subtitle="What the paper portfolio holds and has done" />
        <Empty>The book holds no portfolio.</Empty>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Paper book"
        subtitle={<>Recorded each night after the price capture. Paper money; nothing here places an order.</>}
        aside={
          <div className="paper__dim">
            read {new Date(data.generated_at).toLocaleTimeString()}
          </div>
        }
      />
      <div className="paper__books">
        {data.portfolios.map((book) => (
          <Book key={book.name} book={book} notRecorded={data.not_recorded} />
        ))}
      </div>
      <Provenance lines={data.caveats} summary="What this book is worth" />
    </>
  );
}

/** `heat_limit_exceeded` reads as a phrase; the raw token does not. */
const humanise = (s: string) => s.replace(/_/g, " ");

function Book({ book, notRecorded }: { book: PaperBook; notRecorded: string }) {
  const heading = (
    <h2 className="paper__title">
      {book.name} <Pill tone="neutral">{book.mode}</Pill>
      {book.last_session && <span className="paper__dim">as of {book.last_session}</span>}
    </h2>
  );
  if (!book.recorded) {
    return (
      <div className="paper__book">
        {heading}
        <Unresolved what="No close recorded yet" reason={book.note ?? "Nothing recorded."} />
      </div>
    );
  }
  const holdings = book.holdings ?? [];
  const inFlight = book.in_flight ?? [];
  const recent = book.recent_orders ?? [];
  const closed = book.closed ?? [];
  const refused = book.refused ?? [];
  const decisions = book.decisions ?? [];
  const drawdown = book.drawdown_pct ?? null;

  return (
    <div className="paper__book">
      {heading}
      <StatRow>
        <Stat
          label="Equity"
          value={<Figure value={book.equity} kind="money" />}
          context={`${formatFigure(book.return_since_inception, "percent", 2)} since ${book.inception_date}`}
        />
        <Stat
          label="Cash"
          value={<Figure value={book.cash} kind="money" />}
          context={
            book.equity
              ? `${formatFigure((book.cash ?? 0) / book.equity, "percent", 1)} of equity`
              : undefined
          }
        />
        <Stat
          label="Drawdown"
          // Null is "no peak recorded", not "at the peak".
          value={formatFigure(drawdown, "percent", 2)}
          tone={drawdown !== null && drawdown > 0.1 ? "warning" : "neutral"}
          context={`peak ${formatFigure(book.peak_equity, "money")}`}
        />
        <Stat
          label="Heat"
          value={formatFigure(book.risk?.heat_pct, "percent", 2)}
          tone={(book.risk?.heat_pct ?? 0) > 0.06 ? "warning" : "neutral"}
          context="lost if every stop were hit"
        />
        <Stat
          label="Sessions"
          value={<Figure value={book.sessions_recorded} kind="count" />}
          context={`since ${book.first_session}`}
        />
      </StatRow>

      {(book.equity_history?.length ?? 0) > 1 && <Spark points={book.equity_history!} />}

      {(book.risk?.limit_breaches.length ?? 0) > 0 && (
        <Caution title="Limits breached at the last close">
          {book.risk!.limit_breaches.join(", ")}
        </Caution>
      )}

      <Section title="Holds" count={holdings.length} empty="Flat — no open position.">
        <TableScroller>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th className="r">Qty</th>
                <th className="r">Entry</th>
                <th className="r">Last</th>
                <th className="r">Stop</th>
                <th className="r">Gain</th>
                <th className="r">At risk</th>
                <th className="r">Held</th>
              </tr>
            </thead>
            <tbody>
              {holdings.map((h) => (
                <tr key={h.instrument_id}>
                  <td className="paper__name">{h.reference}</td>
                  <td className="r"><Figure value={h.quantity} kind="quantity" /></td>
                  <td className="r"><Figure value={h.average_entry_price} kind="money" /></td>
                  {/* An em dash when nothing was captured — never the entry
                      price, which would read as a flat position. */}
                  <td className="r"><Figure value={h.last_price} kind="money" /></td>
                  <td className="r"><Figure value={h.stop_price} kind="money" /></td>
                  <td className="r"><Figure value={h.unrealised} kind="money" /></td>
                  <td className="r"><Figure value={h.open_risk} kind="money" /></td>
                  <td className="r">{h.sessions_held ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroller>
      </Section>

      <Section
        title="Waiting to fill"
        count={inFlight.length}
        empty="No order in flight."
      >
        {inFlight.map((o) => (
          <OrderRow key={o.client_order_id} order={o} />
        ))}
      </Section>

      <Section title="Recent orders" count={recent.length} empty="No order placed yet.">
        {recent.map((o) => (
          <OrderRow key={o.client_order_id} order={o} />
        ))}
      </Section>

      {/* Beside what it bought, because a page of purchases alone looks the
          same whether the limits work or not. */}
      {book.refusals_recorded ? (
        <Section
          title="Refused"
          count={refused.length}
          empty={`Nothing refused in the last ${decisions.length} session${
            decisions.length === 1 ? "" : "s"
          }.`}
        >
          {refused.map((r, i) => (
            <div className="paper__row" key={`${r.session}-${r.instrument_id ?? i}-${i}`}>
              <span className="paper__name">{r.reference}</span>
              <Pill tone={r.stage === "risk" || r.stage === "ranker" ? "critical" : "warning"}>
                {r.stage ?? "unknown stage"}
              </Pill>
              {r.reasons.map((reason) => (
                <Pill key={reason} tone="neutral">
                  {humanise(reason)}
                </Pill>
              ))}
              <span className="paper__dim">
                {r.session}
                {r.detail ? ` · ${r.detail}` : ""}
              </span>
            </div>
          ))}
        </Section>
      ) : (
        <Caution title="Not recorded: what the book refused">{notRecorded}</Caution>
      )}

      {decisions.length > 0 && (
        <Section title="Each session" count={decisions.length} empty="">
          {decisions.map((d) => (
            <div className="paper__row" key={d.session}>
              <span className="paper__name">{d.session}</span>
              <span className="paper__dim">{d.summary}</span>
            </div>
          ))}
        </Section>
      )}

      {closed.length > 0 && (
        <Section title="Closed" count={closed.length} empty="">
          {closed.map((c) => (
            <div className="paper__row" key={`${c.instrument_id}-${c.opened_on}`}>
              <span className="paper__name">{c.reference}</span>
              <span className="paper__dim">
                {c.opened_on} → {c.closed_on ?? "—"} · entry{" "}
                {formatFigure(c.average_entry_price, "money")}
              </span>
            </div>
          ))}
        </Section>
      )}

      <Provenance
        lines={[
          `${book.sessions_recorded} sessions recorded, ${book.first_session} to ${book.last_session}`,
          `$${book.initial_capital.toLocaleString()} paper capital from ${book.inception_date}`,
          book.marks_from
            ? `holdings marked at the last close in the ${book.marks_from}`
            : "no forward record attached, so holdings are not marked",
          book.names_from
            ? "tickers resolved per date from the corpus; an ambiguous one shows its id"
            : "no corpus attached, so instruments show their ids",
        ]}
        summary="How this was read"
      />
    </div>
  );
}

function OrderRow({ order }: { order: PaperOrder }) {
  const tone =
    order.status === "filled" ? "good" : order.status === "new" ? "accent" : "neutral";
  return (
    <div className="paper__row">
      <Pill tone={order.side === "buy" ? "accent" : "warning"}>{order.side}</Pill>
      <span className="paper__name">{order.reference}</span>
      <span className="paper__dim">
        {formatFigure(order.quantity, "quantity")} · decided {order.decided_on ?? "—"}
        {order.intended_stop_price !== null &&
          ` · stop ${formatFigure(order.intended_stop_price, "money")}`}
      </span>
      <Pill tone={tone}>{order.status}</Pill>
    </div>
  );
}

/** Equity over the recorded sessions, scaled to its own range. */
function Spark({ points }: { points: { session: string; equity: number }[] }) {
  const values = points.map((p) => p.equity);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const d = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * 100;
      const y = 46 - ((v - lo) / span) * 44;
      return `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  return (
    <Card title={`Equity · ${formatFigure(lo, "money")} to ${formatFigure(hi, "money")}`}>
      <svg
        className="paper__spark"
        viewBox="0 0 100 48"
        preserveAspectRatio="none"
        role="img"
        aria-label={`Equity from ${points[0]?.session ?? ""} to ${points.at(-1)?.session ?? ""}`}
      >
        <path d={d} vectorEffect="non-scaling-stroke" />
      </svg>
    </Card>
  );
}

function Section({
  title: heading,
  count,
  empty,
  children,
}: {
  title: string;
  count: number;
  empty: string;
  children?: ReactNode;
}) {
  return (
    <Card title={`${heading} · ${count}`}>
      {count === 0 ? <p className="paper__dim">{empty}</p> : children}
    </Card>
  );
}
