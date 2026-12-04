import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Caution, Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import { Age } from "@/components/Freshness";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import {
  ApiError,
  getOpportunities,
  type OpportunitiesPayload,
  type OpportunityAction,
  type OpportunityBook,
  type OpportunityRow,
} from "@/lib/api";
import { sessionDay } from "@/lib/dates";
import { READING_WORD, gapText, trailText, volatility } from "@/lib/opportunities";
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
 *
 * Any recorded close can be read as it stood (`?session=`), and each stock
 * carries its recorded trail: how it has moved against the line over the last
 * closes, from the record only, so the trail starts where the record does
 * (src/tradeit/api/opportunities_route.py says why it is not recomputed).
 */
export function OpportunitiesView() {
  const [params] = useSearchParams();
  const session = params.get("session");
  const { data, error, loading } = useAsync(() => getOpportunities(session), [session]);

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
  const [, setParams] = useSearchParams();
  const pick = (session: string | null) =>
    setParams(session ? new URLSearchParams({ session }) : new URLSearchParams());
  return (
    <>
      <PageHeader
        title="Opportunities"
        subtitle="What each horizon would consider at a close, and why or why not."
        aside={book?.observed ? <CloseStamp book={book} onPick={pick} /> : undefined}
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
          <div key={p.name}>
            {!p.latest && (
              <p className="opps__earlier" role="note">
                An earlier close: what the book held, bought and refused is as it stood then.{" "}
                <button type="button" className="opps__link" onClick={() => pick(null)}>
                  Go to the latest close
                </button>
              </p>
            )}
            <Swing book={p} rule={data.rule} />
          </div>
        ) : p.sessions ? (
          <Caution key={p.name} title="That close is not recorded">
            {capitalise(p.note)}.{" "}
            <button type="button" className="opps__link" onClick={() => pick(null)}>
              Go to the latest close
            </button>
          </Caution>
        ) : (
          <Caution key={p.name} title={`Nothing recorded for ${p.name} yet`}>
            {capitalise(p.note)}.
          </Caution>
        ),
      )}
    </>
  );
}

/** Which close is shown, and every other recorded close to choose from. */
function CloseStamp({
  book,
  onPick,
}: {
  book: Extract<OpportunityBook, { observed: true }>;
  onPick: (session: string | null) => void;
}) {
  return (
    <div className="opps__stamp">
      <label className="opps__pick">
        <span>at the close of</span>
        <select
          value={book.session}
          onChange={(e) => onPick(e.target.value === book.sessions[0] ? null : e.target.value)}
        >
          {book.sessions.map((d) => (
            <option key={d} value={d}>
              {sessionDay(d)}
            </option>
          ))}
        </select>
      </label>
      {book.latest && <Age sessions={book.sessions_behind} />}
    </div>
  );
}

const NEAR_SHOWN = 12;

type Rule = OpportunitiesPayload["rule"];
type Observed = Extract<OpportunityBook, { observed: true }>;

function Swing({ book, rule }: { book: Observed; rule: Rule }) {
  const { rows, watched, latest, record_from: from } = book;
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
      <Card title={`Signalled at ${latest ? "the last" : "this"} close · ${signalled.length}`}>
        {signalled.length === 0 ? (
          <p className="opps__dim">
            No stock's {fast} average crossed above its {slowName} at this close. Of the{" "}
            {watched} watched, the nearest are below.
          </p>
        ) : (
          <ul className="opps__cards">
            {signalled.map((r) => (
              <li key={r.instrument_id}>
                <Candidate row={r} rule={rule} from={from} latest={latest} />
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
        <RowList rows={near} slow={rule.slow} from={from} latest={latest} />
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
          <RowList rows={above} slow={rule.slow} from={from} latest={latest} />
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
        <strong>The bars</strong> beside each stock are its {fast} average against its{" "}
        {slowName} at each recorded close, oldest first: above the middle line is above, below
        is below. They start where the record does, {sessionDay(from)}, and grow a close a
        night; they are not recomputed from older prices.
      </p>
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

function Candidate({
  row,
  rule,
  from,
  latest,
}: {
  row: OpportunityRow;
  rule: Rule;
  from: string;
  latest: boolean;
}) {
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
        <BookPill action={row.book} latest={latest} />
        <Trail row={row} from={from} />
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

function RowList({
  rows,
  slow,
  from,
  latest,
}: {
  rows: OpportunityRow[];
  slow: number;
  from: string;
  latest: boolean;
}) {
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
            <BookPill action={r.book} latest={latest} />
            <Trail row={r} from={from} />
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

/**
 * The stock's recorded trail: a bar per close for how far its short average
 * sat from its long one, and a line saying what the trail shows. The bars are
 * scaled to the stock's own largest gap in the trail, so they show its path
 * to the line, not a size to compare across stocks; the label carries every
 * reading in words for anyone not reading the picture.
 */
function Trail({ row, from }: { row: OpportunityRow; from: string }) {
  const text = trailText(row, from);
  const trail = row.trail;
  const drawn = trail.length > 1;
  if (!text && !drawn) return null;
  const biggest = Math.max(...trail.map((t) => Math.abs(t.gap ?? 0)), 1e-9);
  const W = 9;
  const H = 24;
  const label = trail
    .map(
      (t) =>
        `${sessionDay(t.session, false)}: ${
          t.group === "not_considered" || t.gap === null
            ? READING_WORD[t.group]
            : Math.abs(t.gap) < 0.0005
              ? `level${t.group === "signalled" ? ", signalled" : ""}`
              : `${formatFigure(Math.abs(t.gap), "percent", 1)} ${t.gap >= 0 ? "above" : "below"}${
                t.group === "signalled" ? ", signalled" : ""
              }`
        }`,
    )
    .join("; ");
  return (
    <div className="opps__trail">
      {drawn && (
        <svg
          className="opps__bars"
          width={trail.length * W}
          height={H}
          viewBox={`0 0 ${trail.length * W} ${H}`}
          role="img"
          aria-label={`Recorded closes, oldest first. ${label}.`}
        >
          <line x1={0} x2={trail.length * W} y1={H / 2} y2={H / 2} className="opps__axis" />
          {trail.map((t, i) => {
            const h = t.gap === null ? 0 : (Math.abs(t.gap) / biggest) * (H / 2 - 1);
            return (
              <rect
                key={t.session}
                x={i * W + 1}
                width={W - 2}
                y={t.gap !== null && t.gap >= 0 ? H / 2 - h : H / 2}
                height={Math.max(h, 0.5)}
                className={`opps__bar is-${t.group}`}
              />
            );
          })}
        </svg>
      )}
      {text && <span className="opps__dim">{text}</span>}
    </div>
  );
}

function BookPill({ action, latest }: { action: OpportunityAction | null; latest: boolean }) {
  if (!action) return null;
  if (action.kind === "bought") {
    return (
      <Pill tone="good">{latest ? "book buys at the next open" : "book decided to buy"}</Pill>
    );
  }
  if (action.kind === "held") return <Pill tone="neutral">held since {action.since}</Pill>;
  return <Pill tone="warning">refused</Pill>;
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
