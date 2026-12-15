import { Link } from "react-router-dom";
import { PageHeader } from "@/components/Primitives";
import "./RoadmapView.css";

/**
 * **What is built and waiting, what it would add, and what it waits for.**
 *
 * Still the `UNRESOLVED` discipline applied to the product surface: nothing
 * here has a screen, because it has produced nothing, and a screen over sample
 * data is the thing this project refuses everywhere else.
 *
 * Rewritten 2026-12-15. It had described each item by its module and line
 * count ("src/tradeit/patterns/, 11,013 lines"), which tells the person
 * deciding what to run next nothing; and one entry had stopped being true --
 * "no strategy has ever been authored or stored", beside a Strategies screen
 * showing one. Each entry below was checked that day: the patterns, breakouts
 * and market-condition tables in research-01 hold no rows, and the two
 * decisions are the owner's, as recorded in docs/STRATEGY_BUILDER.md §11.4 and
 * ADR-0030. No dates are promised, because none has been set.
 *
 * Two groups, because the difference is who moves next: work that can simply
 * be run, and work the owner has decided to leave.
 */
interface Item {
  name: string;
  adds: string;
  waits: string;
}

const WAITING: Item[] = [
  {
    name: "Chart patterns",
    adds: "Finds twelve kinds of price pattern in a stock's chart, and follows each one from forming to finished.",
    waits:
      "A scan of the full price history. It has only been run on a small set of companies that are still trading, which cannot say how often a pattern works.",
  },
  {
    name: "Breakouts",
    adds: "Spots a price moving out of a pattern, and scores how convincing the move is.",
    waits: "Chart patterns, since a breakout is measured from a pattern's edge.",
  },
  {
    name: "Market conditions",
    adds: "Reads the market as a whole: rising or falling, how many stocks are taking part, which sectors lead.",
    waits: "A first run over the price history. Nothing has been calculated yet.",
  },
  {
    name: "Whole-market screener",
    adds: "Looks through every company in the research data at once, not only the stocks the buy signal watches.",
    waits:
      "Figures worked out in advance. Valuing one company takes seconds, far too slow to do for thousands while you wait.",
  },
];

const DECIDED: Item[] = [
  {
    name: "Testing your own strategy",
    adds: "Runs a draft from the Strategies screen as a backtest, and keeps the result.",
    waits: "You put this on hold on 4 December 2026, until there is new information worth testing.",
  },
  {
    name: "Day trading",
    adds: "A third portfolio that buys and sells within the day.",
    waits:
      "It needs paid minute-by-minute prices, which you decided not to buy. It stays off rather than making do with daily prices.",
  },
];

export function RoadmapView() {
  return (
    <>
      <PageHeader
        title="Roadmap"
        subtitle="Parts of TradeIt that are designed or built but have produced nothing yet, so they have no screen."
      />
      <Group title="Waiting for work" why="Needs first" items={WAITING} />
      <Group title="Set aside, by your decision" why="Why" items={DECIDED} />
      <p className="road__end">
        What runs today is on <Link to="/today">Today</Link>, and the rules behind it are on{" "}
        <Link to="/strategies">Strategies</Link>.
      </p>
    </>
  );
}

function Group({ title, why, items }: { title: string; why: string; items: Item[] }) {
  return (
    <section className="road">
      <h2 className="road__group">{title}</h2>
      {items.map((item) => (
        <article className="road__item" key={item.name}>
          <h3>{item.name}</h3>
          <div>
            <p>{item.adds}</p>
            <p className="road__waits">
              <span>{why}</span> {item.waits}
            </p>
          </div>
        </article>
      ))}
    </section>
  );
}
