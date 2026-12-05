import { Link } from "react-router-dom";
import { formatFigure } from "@/components/Figure";
import { Age } from "@/components/Freshness";
import { Trail } from "@/components/Trail";
import { getPaperHolding, type PaperHoldingOf, type StockHorizons } from "@/lib/api";
import { sessionDay } from "@/lib/dates";
import { forAndAgainst, gapText } from "@/lib/opportunities";
import { reasonsText } from "@/lib/reasons";
import { useAsync } from "@/lib/useAsync";
import "./StockContext.css";

/**
 * What each horizon says about this stock, above the research about it.
 *
 * The stock page answered "is this a great stock" — price, valuation, filings
 * — and nothing about the only question that may authorise a trade: what it is
 * to this portfolio right now. This section answers it per horizon, kept
 * apart, because a stock may reach different conclusions at different
 * horizons and one blended verdict would destroy exactly that.
 *
 * Swing is the rule's own reading of the stock at the last close — **the same
 * row Opportunities shows** (`stock_reading` in opportunities_route.py), so
 * the two screens cannot disagree — with its trail, the evidence for and
 * against, and what the paper book did. Day and Retirement say why they have
 * nothing, in the system's words. Nothing here rates the stock: the rule is
 * unproven (ADR-0040), and the section says so.
 */
export function StockContext({ securityId }: { securityId: string }) {
  const { data, error } = useAsync(() => getPaperHolding(securityId), [securityId]);
  if (error) {
    return (
      <section className="stockctx" aria-label="By horizon">
        <div className="stockctx__cell">
          <div className="stockctx__label">By horizon</div>
          <div className="stockctx__dim">
            No paper book is attached, so no horizon's reading of this stock can be shown. Start
            the dashboard with --paper.
          </div>
        </div>
      </section>
    );
  }
  if (!data) return null;
  const { horizons } = data;
  const books = new Map(data.portfolios.map((b) => [b.name, b]));
  return (
    <section className="stockctx" aria-label="By horizon">
      <div className="stockctx__horizons">
        <Unserved name="Day" why={horizons.horizons.day} />
        <div className="stockctx__cell stockctx__cell--on">
          <div className="stockctx__label">Swing</div>
          {horizons.portfolios.length === 0 && (
            <p className="stockctx__dim">The paper record holds no portfolio.</p>
          )}
          {horizons.portfolios.map((p) => (
            <Swing
              key={p.name}
              reading={p}
              book={books.get(p.name)}
              rule={horizons.rule}
              securityId={securityId}
            />
          ))}
          <p className="stockctx__caveat">{horizons.caveat}</p>
        </div>
        <Unserved name="Retirement" why={horizons.horizons.retirement} />
      </div>
    </section>
  );
}

function Unserved({ name, why }: { name: string; why: string | undefined }) {
  return (
    <div className="stockctx__cell">
      <div className="stockctx__label">{name}</div>
      <div className="stockctx__dim">{why ?? "No strategy serves this horizon."}</div>
    </div>
  );
}

type Reading = StockHorizons["portfolios"][number];
type Rule = StockHorizons["rule"];

/** The swing rule's reading of this stock in one paper book, in words. */
function Swing({
  reading,
  book,
  rule,
  securityId,
}: {
  reading: Reading;
  book: PaperHoldingOf | undefined;
  rule: Rule;
  securityId: string;
}) {
  if (!reading.observed) {
    return <p className="stockctx__dim">{capitalise(reading.note)}.</p>;
  }
  const row = reading.row;
  const { forIt, against } = row ? forAndAgainst(row, rule) : { forIt: [], against: [] };
  return (
    <div className="stockctx__swing">
      <p className="stockctx__when">
        At the {sessionDay(reading.session)} close <Age sessions={reading.sessions_behind} />
      </p>
      <p className="stockctx__status">{status(reading, rule)}</p>
      {row && <Trail row={row} from={reading.record_from} />}
      {row && (forIt.length > 0 || against.length > 0) && (
        <div className="stockctx__pros">
          <Reasons title="For" items={forIt} />
          <Reasons title="Against" items={against} />
        </div>
      )}
      {book && (
        <p>
          <span className="stockctx__label">In {book.name}</span> {describe(book)}
        </p>
      )}
      <div className="stockctx__links">
        {row && (
          <Link to={`/ask?session=${reading.session}&instrument=${securityId}`}>
            Ask why, at the {sessionDay(reading.session, false)} close
          </Link>
        )}
        <Link to="/opportunities">See it beside every stock the rule watches</Link>
      </div>
    </div>
  );
}

/** Where the stock stands against the rule's line, in one sentence. */
export function status(reading: Extract<Reading, { observed: true }>, rule: Rule): string {
  const row = reading.row;
  const slow = `${rule.slow}-day`;
  if (row === null) {
    return `Not watched: the swing rule watches ${reading.watched} stocks, and this is not one of them, so it can neither signal nor be bought.`;
  }
  switch (row.group) {
    case "signalled":
      return `Signalled: its ${rule.fast}-day average crossed above its ${slow} at this close, which is the rule's buy signal.`;
    case "below":
      return `No signal: its ${rule.fast}-day average is ${gapText(row.gap, rule.slow)}. A close that lifts it above is the rule's buy signal.`;
    case "above":
      return `No new signal: its ${rule.fast}-day average is already ${gapText(row.gap, rule.slow)}. It signals again only after falling back below and crossing.`;
    default:
      return row.excluded
        ? `Not considered: ${row.excluded}.`
        : `Not considered yet: ${row.sessions_held} of the ${rule.slow} sessions of history the averages need.`;
  }
}

function Reasons({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <div className="stockctx__label">{title}</div>
      {items.length === 0 ? (
        <p className="stockctx__dim">Nothing recorded.</p>
      ) : (
        <ul className="stockctx__reasons">
          {items.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function describe(book: PaperHoldingOf): string {
  if (book.held) {
    const stop =
      book.held.stop_price !== null ? `, stop ${formatFigure(book.held.stop_price, "money")}` : "";
    const short = book.held.side === "short";
    return `${short ? "Short" : "Holds"} ${formatFigure(book.held.quantity, "quantity")} shares since ${book.held.opened_on}, ${short ? "sold short" : "bought"} at ${formatFigure(book.held.average_entry_price, "money")}${stop}.`;
  }
  const parts: string[] = ["Not held."];
  if (book.times_closed > 0) {
    parts.push(
      `Traded ${book.times_closed} time${book.times_closed === 1 ? "" : "s"}, last sold ${book.last_closed_on}.`,
    );
  }
  if (book.last_refused) {
    parts.push(
      `Last refused ${book.last_refused.session}: ${reasonsText(book.last_refused.reasons).toLowerCase()}.`,
    );
  }
  if (parts.length === 1) parts.push("The book has never bought or refused it.");
  return parts.join(" ");
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
