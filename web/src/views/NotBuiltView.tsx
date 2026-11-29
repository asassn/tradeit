import { Link } from "react-router-dom";
import { Card, PageHeader } from "@/components/Primitives";
import "./NotBuiltView.css";

/**
 * The things TradeIt is for that do not exist yet. Opportunities and
 * Strategies left this file on 2026-11-28, when each was built.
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
