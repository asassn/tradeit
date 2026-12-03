import { formatFigure } from "@/components/Figure";
import { getPaperHolding, type PaperHoldingOf } from "@/lib/api";
import { reasonsText } from "@/lib/reasons";
import { useAsync } from "@/lib/useAsync";
import "./StockContext.css";

/**
 * What this stock is to the portfolio, above the research about it.
 *
 * The stock page answered "is this a great stock" — price, valuation, filings
 * — and nothing about the only question that may authorise a trade: what it is
 * to this portfolio right now. This strip says what the paper book did with it,
 * and the row under it says, per horizon, what the system can conclude.
 */
export function StockContext({ securityId }: { securityId: string }) {
  return (
    <div className="stockctx">
      <InYourPortfolio securityId={securityId} />
      <ByHorizon />
    </div>
  );
}

function InYourPortfolio({ securityId }: { securityId: string }) {
  const { data, error } = useAsync(() => getPaperHolding(securityId), [securityId]);
  if (error) {
    return (
      <div className="stockctx__cell">
        <div className="stockctx__label">In your portfolio</div>
        <div className="stockctx__dim">No paper book attached.</div>
      </div>
    );
  }
  if (!data) return null;
  return (
    <>
      {data.portfolios.map((book) => (
        <div className="stockctx__cell" key={book.name}>
          <div className="stockctx__label">In {book.name}</div>
          <div>{describe(book)}</div>
        </div>
      ))}
    </>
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

/**
 * Each horizon kept separate, because a ticker may reach different
 * conclusions at different horizons and one blended verdict would destroy
 * exactly that. What each says today is the honest thing: nothing survives as
 * a strategy (ADR-0040 -- one signal survives as a signal, which is not a
 * reason to trade), Day has no data (ADR-0030) and Retirement no strategy.
 * **Update these when that changes**; they are statements about the system,
 * not about this stock, which is why they say so.
 */
const HORIZONS: [string, string][] = [
  ["Day", "Not running: needs intraday prices the system does not have."],
  [
    "Swing",
    "No strategy here has a proven edge, for any stock. The paper book trades this horizon with an unproven baseline.",
  ],
  ["Retirement", "Not running: no strategy has been defined for it."],
];

function ByHorizon() {
  return (
    <div className="stockctx__horizons" aria-label="By horizon">
      {HORIZONS.map(([name, text]) => (
        <div className="stockctx__cell" key={name}>
          <div className="stockctx__label">{name}</div>
          <div className="stockctx__dim">{text}</div>
        </div>
      ))}
    </div>
  );
}
