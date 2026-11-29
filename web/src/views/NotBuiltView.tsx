import { Link } from "react-router-dom";
import { Card, PageHeader } from "@/components/Primitives";
import "./NotBuiltView.css";

/**
 * Three of the five things TradeIt is for, which do not exist yet.
 *
 * They are in the menu anyway (docs/PRODUCT_GAP_2026-11-28.md): a menu showing
 * only what is built would make the product look finished and hide the
 * distance to its purpose. Each page says what the screen is for, what
 * already exists toward it, and what it still needs. Never sample data — the
 * thing this project refuses everywhere else.
 */
interface NotBuilt {
  title: string;
  purpose: string;
  exists: string;
  needs: string;
  /** Where the nearest thing that does exist can be seen. */
  see?: { label: string; to: string };
}

function NotBuiltPage({ title, purpose, exists, needs, see }: NotBuilt) {
  return (
    <>
      <PageHeader title={title} subtitle={purpose} />
      <Card title="Not built yet">
        <dl className="notbuilt">
          <dt>What exists</dt>
          <dd>{exists}</dd>
          <dt>What it needs</dt>
          <dd>{needs}</dd>
        </dl>
        {see && (
          <p className="notbuilt__see">
            Nearest working screen: <Link to={see.to}>{see.label}</Link>
          </p>
        )}
      </Card>
    </>
  );
}

export function OpportunitiesView() {
  return (
    <NotBuiltPage
      title="Opportunities"
      purpose="What each horizon would consider today, ranked, with the reasons for and against."
      exists="A scanner that records what each stock did and did not trigger, with reasons (src/tradeit/scanning/). The paper book already ranks its own candidates every night and lists what it refused."
      needs="A summary table computed overnight. Valuing one stock takes about 3.5 seconds against the 73 GB research corpus, so the market cannot be scanned each time the page opens."
      see={{ label: "Today — refused at the last close", to: "/today" }}
    />
  );
}

export function StrategiesView() {
  return (
    <NotBuiltPage
      title="Strategies"
      purpose="Each strategy as a card: what it does, its evidence, where it stands (research, backtest, paper, live), and create, edit or compare one without code."
      exists="One strategy, written in code: the moving-average baseline, which the paper book runs every night. The format for declaring strategies and the stages they move through exist (src/tradeit/strategy/); no strategy has been stored through them yet."
      needs="Storing strategy versions, and the screens over them. And a strategy worth promoting: 145 research trials found none that beats simply holding the stocks (ADR-0040)."
      see={{ label: "Strategy runs", to: "/evidence/runs" }}
    />
  );
}

export function AskView() {
  return (
    <NotBuiltPage
      title="Ask"
      purpose="Ask why — why the book bought, sold or refused something — and get the system's recorded reasoning, never an invented one."
      exists="The record it would answer from: every decision and refusal the paper book makes, each with its reason, and from 28 November 2026 every fill."
      needs="The assistant itself. Nothing is built."
      see={{ label: "Decisions", to: "/decisions" }}
    />
  );
}
