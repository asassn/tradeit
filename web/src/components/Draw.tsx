import { Link } from "react-router-dom";
import { formatFigure } from "@/components/Figure";
import { Age } from "@/components/Freshness";
import { Card, Finding } from "@/components/Primitives";
import type { DrawPick, RetirementDraws } from "@/lib/api";
import { plainDay } from "@/lib/dates";
import { reasonsText } from "@/lib/reasons";
import "./Draw.css";

/**
 * **Retirement on Opportunities: the last draw, and what became of it.**
 *
 * Swing's half of the page ranks stocks by how near each is to a buy signal.
 * Retirement has no signal: four times a year it draws a random fifth of the
 * stocks that qualify and reads nothing in between. Showing it in Swing's
 * shape would invent a nearness that does not exist, so this says who was
 * drawn, who was bought, who was passed over and why, and when the next draw
 * is.
 *
 * **The yardstick sits in the same row, not in a list of its own.** Both
 * portfolios are dealt the same stocks, so a row where one has sold and the
 * other still holds is the stop-loss at work, which is the only thing this
 * pair exists to show.
 */
export function RetirementDraw({ draws }: { draws: RetirementDraws }) {
  const own = draws.portfolios.find((p) => p.role === "strategy") ?? draws.portfolios[0];
  if (!own) {
    return (
      <p className="draw__none">
        No Retirement portfolio is attached. Start the dashboard with its file as another --paper.
      </p>
    );
  }
  const yardstick = draws.portfolios.find((p) => p.role === "yardstick");
  const next = own.next_draw ? `The next draw is set for ${plainDay(own.next_draw)}.` : "";
  if (!own.drawn_on) {
    return <Finding says={`Nothing has been drawn yet. ${next}`} />;
  }

  const theirs = new Map((yardstick?.picks ?? []).map((p) => [p.instrument_id, p]));
  const rows = own.picks.map((p) => ({ own: p, other: theirs.get(p.instrument_id) ?? null }));
  const bought = rows.filter((r) => r.own.bought || r.other?.bought);
  const passed = rows.filter((r) => !r.own.bought && !r.other?.bought).map((r) => r.own);
  const count = own.picks.filter((p) => p.bought).length;
  const groups = new Map<string, DrawPick[]>();
  for (const p of passed) {
    const why = passedText(p.reasons);
    groups.set(why, [...(groups.get(why) ?? []), p]);
  }

  return (
    <>
      <Finding
        says={`On ${plainDay(own.drawn_on)} it drew ${own.picks.length} stocks at random and decided to buy ${count === own.picks.length ? "all of them" : `${count} of them`}.`}
      >
        <p>
          {next} Until then it looks for nothing new to buy.{" "}
          <Age sessions={own.sessions_behind} />
        </p>
      </Finding>

      <Card
        title={own.picks.some((p) => p.standing?.kind === "waiting") ? "To buy at the next open" : "Bought"}
        count={bought.length}
      >
        <ul className="draw__rows">
          <li className="draw__row draw__row--head" aria-hidden="true">
            <span>Stock</span>
            <span>With stop-losses</span>
            {yardstick && <span>Yardstick, without them</span>}
          </li>
          {bought.map((r) => (
            <li className="draw__row" key={r.own.instrument_id}>
              <Name pick={r.own} />
              <span>
                <span className="draw__which">With stop-losses: </span>
                {outcome(r.own)}
              </span>
              {yardstick && (
                <span className="draw__other">
                  <span className="draw__which">Yardstick: </span>
                  {r.other ? outcome(r.other) : "not drawn"}
                </span>
              )}
            </li>
          ))}
        </ul>
      </Card>

      {passed.length > 0 && (
        <Card title="Drawn and passed over" count={passed.length}>
          {[...groups].map(([why, picks]) => (
            <div className="draw__passed" key={why}>
              <p>{why}.</p>
              <p className="draw__names">
                {picks.map((p) => (
                  <Name pick={p} key={p.instrument_id} />
                ))}
              </p>
            </div>
          ))}
        </Card>
      )}
    </>
  );
}

/**
 * Why a drawn stock was passed over. The position limit is worded for a draw:
 * the places are mostly taken by stocks from the same draw, so "already
 * holding the most positions" was untrue of a portfolio holding nothing yet.
 */
function passedText(reasons: readonly string[]): string {
  return reasons.length === 1 && reasons[0] === "max_positions"
    ? "No places left: the stocks drawn ahead of these took the last ones"
    : reasonsText(reasons);
}

function Name({ pick }: { pick: DrawPick }) {
  return (
    <Link className="draw__name" to={`/securities/${pick.instrument_id}`}>
      {pick.ticker ?? `#${pick.instrument_id}`}
    </Link>
  );
}

/** What one portfolio did with a stock it drew, and where that stands. */
export function outcome(pick: DrawPick): string {
  if (!pick.bought) return `Passed over: ${passedText(pick.reasons).toLowerCase()}`;
  const shares = `${formatFigure(pick.quantity, "count")} shares`;
  switch (pick.standing?.kind) {
    case "held":
      return `Holds it since ${plainDay(pick.standing.since)}`;
    case "sold":
      return pick.standing.on ? `Sold on ${plainDay(pick.standing.on)}` : "Sold";
    case "unfilled":
      return `Ordered ${shares}, which never filled`;
    default:
      return `Buys ${shares} at the next open`;
  }
}
