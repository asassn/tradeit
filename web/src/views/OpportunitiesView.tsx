import { useState } from "react";
import { Link } from "react-router-dom";
import { Caution, Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import { Age } from "@/components/Freshness";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import {
  ApiError,
  getOpportunities,
  type OpportunitiesPayload,
  type OpportunityAction,
  type OpportunityRow,
} from "@/lib/api";
import { gapText, volatility } from "@/lib/opportunities";
import { reasonsText } from "@/lib/reasons";
import { useAsync } from "@/lib/useAsync";
import "./OpportunitiesView.css";

/**
 * Opportunities: what each horizon would consider at the last close, and why.
 *
 * Read from what the nightly run recorded about every stock its rule watches
 * -- never a scan run when the page opens -- beside what the book did. The
 * order is the rule's own: candidates by how far they cleared the line, the
 * rest by how near each is to it. **Nothing here rates a stock**: the rule is
 * unproven (ADR-0040), and the screen says so before anything else.
 *
 * Reasons for and against are stated only where the system has evidence: the
 * rule's own signal, the book's refusal and its reasons, missing prices, and
 * volatility -- the one measured signal that survives, in both directions.
 */
export function OpportunitiesView() {
  const { data, error, loading } = useAsync(() => getOpportunities(), []);

  if (loading) return <Spinner />;
  if (error) {
    return (
      <>
        <PageHeader title="Opportunities" />
        <Unresolved
          what="Opportunities"
          reason={
            error instanceof ApiError && error.status === 501
              ? "No paper book is attached. The screen reads what the nightly run recorded; start the dashboard with --paper."
              : error.message
          }
        />
      </>
    );
  }
  if (!data) return null;
  return <Opportunities data={data} />;
}

function Opportunities({ data }: { data: OpportunitiesPayload }) {
  const book = data.portfolios[0];
  return (
    <>
      <PageHeader
        title="Opportunities"
        subtitle="What each horizon would consider at the last close, and why or why not."
        aside={
          book?.observed ? (
            <div className="opps__stamp">
              at the {book.session} close <Age sessions={book.sessions_behind} />
            </div>
          ) : undefined
        }
      />
      <p className="opps__caveat">{data.caveat}</p>

      <div className="opps__horizons" aria-label="By horizon">
        <div className="opps__horizon">
          <div className="opps__label">Day</div>
          <div className="opps__dim">{data.horizons.day}</div>
        </div>
        <div className="opps__horizon opps__horizon--on">
          <div className="opps__label">Swing</div>
          <div>{data.rule.text}</div>
        </div>
        <div className="opps__horizon">
          <div className="opps__label">Retirement</div>
          <div className="opps__dim">{data.horizons.retirement}</div>
        </div>
      </div>

      {data.portfolios.length === 0 && (
        <Unresolved what="Swing" reason="The paper record holds no portfolio." />
      )}
      {data.portfolios.map((p) =>
        p.observed ? (
          <Swing key={p.name} rows={p.rows} watched={p.watched} rule={data.rule} />
        ) : (
          <Caution key={p.name} title={`Nothing recorded for ${p.name} yet`}>
            {capitalise(p.note)}.
          </Caution>
        ),
      )}
    </>
  );
}

const NEAR_SHOWN = 12;

type Rule = OpportunitiesPayload["rule"];

function Swing({ rows, watched, rule }: { rows: OpportunityRow[]; watched: number; rule: Rule }) {
  const fast = `${rule.fast}-day`;
  const slowName = `${rule.slow}-day`;
  const [allNear, setAllNear] = useState(false);
  const by = (g: OpportunityRow["group"]) => rows.filter((r) => r.group === g);
  const signalled = by("signalled");
  const below = by("below");
  const above = by("above");
  const out = by("not_considered");
  const near = allNear ? below : below.slice(0, NEAR_SHOWN);

  return (
    <div className="opps__groups">
      <Card title={`Signalled at the last close · ${signalled.length}`}>
        {signalled.length === 0 ? (
          <p className="opps__dim">
            No stock's {fast} average crossed above its {slowName} at this close. Of the{" "}
            {watched} watched, the nearest are below.
          </p>
        ) : (
          <ul className="opps__cards">
            {signalled.map((r) => (
              <li key={r.instrument_id}>
                <Candidate row={r} rule={rule} />
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title={`Closest to a signal · ${below.length}`}>
        <p className="opps__dim opps__lead">
          {fast} average below the {slowName}, nearest first. A close that lifts it above is the
          rule's buy signal.
        </p>
        <RowList rows={near} slow={rule.slow} />
        {below.length > NEAR_SHOWN && (
          <button type="button" className="opps__more" onClick={() => setAllNear((v) => !v)}>
            {allNear ? "Show the nearest only" : `Show all ${below.length}`}
          </button>
        )}
      </Card>

      <Card title={`Already above · ${above.length}`}>
        <details>
          <summary className="opps__dim">
            {fast} average above the {slowName}. No new signal until it falls back below and
            crosses again.
          </summary>
          <RowList rows={above} slow={rule.slow} />
        </details>
      </Card>

      {out.length > 0 && (
        <Card title={`Not considered · ${out.length}`}>
          <ul className="opps__out">
            {out.map((r) => (
              <li key={r.instrument_id}>
                <Ticker row={r} />:{" "}
                {r.excluded
                  ? `not shown to the rule — ${r.excluded}.`
                  : `only ${r.sessions_held} of the ${rule.slow} sessions of history the averages need.`}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <p className="opps__dim opps__foot">
        <strong>Volatility</strong> is how much the price moved day to day over the last 60
        sessions. It is the one
        measured signal that has held up: quieter stocks earned more out of sample. As a
        portfolio on its own it did not make money (signal scoreboard §35, §37). The rule
        itself does not read it.
      </p>
    </div>
  );
}

function Candidate({ row, rule }: { row: OpportunityRow; rule: Rule }) {
  const forIt = [
    `The rule's buy signal: the ${rule.fast}-day average crossed above the ${rule.slow}-day.`,
  ];
  const against: string[] = [];
  const vol = volatility(row);
  if (vol) (vol.good ? forIt : against).push(vol.text);
  if (row.book?.kind === "refused") {
    against.push(`The book refused it: ${reasonsText(row.book.reasons).toLowerCase()}.`);
  }
  if (!row.printed) against.push("No price at this close; the averages are from an earlier one.");
  return (
    <div className="opps__card">
      <div className="opps__head">
        <Ticker row={row} />
        <span className="opps__num">{formatFigure(row.close, "money")}</span>
        <span className="opps__dim">{gapText(row.gap, rule.slow)}</span>
        <BookPill action={row.book} />
      </div>
      <div className="opps__pros">
        <Reasons title="For" items={forIt} />
        <Reasons title="Against" items={against} empty="Nothing recorded against it." />
      </div>
    </div>
  );
}

function Reasons({ title, items, empty }: { title: string; items: string[]; empty?: string }) {
  return (
    <div>
      <div className="opps__label">{title}</div>
      {items.length === 0 ? (
        <p className="opps__dim">{empty}</p>
      ) : (
        <ul className="opps__reasons">
          {items.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RowList({ rows, slow }: { rows: OpportunityRow[]; slow: number }) {
  return (
    <ul className="opps__rows">
      {rows.map((r) => {
        const vol = volatility(r);
        return (
          <li key={r.instrument_id} className="opps__row">
            <Ticker row={r} />
            <span className="opps__num">{formatFigure(r.close, "money")}</span>
            <span className="opps__gap">{gapText(r.gap, slow)}</span>
            <span className={`opps__vol${vol ? (vol.good ? " is-good" : " is-bad") : ""}`}>
              {vol ? vol.short : "volatility not measured"}
            </span>
            {!r.printed && <span className="opps__dim">no price at this close</span>}
            <BookPill action={r.book} />
          </li>
        );
      })}
    </ul>
  );
}

function Ticker({ row }: { row: OpportunityRow }) {
  return (
    <Link className="opps__ticker" to={`/securities/${row.instrument_id}`}>
      {row.ticker ?? `#${row.instrument_id}`}
    </Link>
  );
}

function BookPill({ action }: { action: OpportunityAction | null }) {
  if (!action) return null;
  if (action.kind === "bought") return <Pill tone="good">book buys at the next open</Pill>;
  if (action.kind === "held") return <Pill tone="neutral">held since {action.since}</Pill>;
  return <Pill tone="warning">refused</Pill>;
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
