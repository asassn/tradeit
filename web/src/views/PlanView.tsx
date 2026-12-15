import type { ReactNode } from "react";
import {
  Caution,
  Provenance,
  Unresolved,
} from "@/components/Absence";
import { Figure, formatFigure } from "@/components/Figure";
import { Age } from "@/components/Freshness";
import {
  Card,
  Empty,
  Finding,
  PageHeader,
  Pill,
  Spinner,
  Stat,
  StatRow,
  TableScroller,
} from "@/components/Primitives";
import { getPlan, type Plan, type PlanHolding, type PlanHorizon } from "@/lib/api";
import { plainDay } from "@/lib/dates";
import { withoutRefs } from "@/lib/plain";
import { reasonText } from "@/lib/reasons";
import { useAsync } from "@/lib/useAsync";
import "./PlanView.css";

/**
 * **What the rules would do with a portfolio somebody writes down, and what
 * they would refuse.** The home screen until 2026-11-28, when Today took that
 * place with the recorded book; this stayed for the hypothetical.
 *
 * **The outcome is the first sentence** (2026-12-15). It had been spread over
 * four cards, two of them usually saying "0", so the one thing the page is
 * for -- what would it do? -- had to be assembled by the reader. An empty
 * list no longer gets a card, and its reason moved into that sentence's
 * paragraph: nothing signalled and everything refused still read differently.
 *
 * **The refusals are why the screen is trustworthy rather than merely
 * useful.** A page showing only what a system would buy looks identical
 * whether its limits are working or absent. Each refusal therefore names every
 * limit that bound it and the standing it would have had, which is the only
 * way a cap's cost is legible rather than invisible.
 *
 * **Absence is rendered, not omitted.** Four controls in this codebase cannot
 * fire as currently wired, and a screen listing only what fired could not be
 * told apart from one where everything was armed.
 *
 * **The horizons sit side by side and nothing is computed across them.** A
 * ticker may reach different conclusions at different horizons, and one
 * blended number would destroy exactly the information the three-horizon
 * architecture preserves. There is no total row, by decision.
 */

/** Fixed order, so the columns do not reshuffle as availability changes. */
const ORDER = ["day", "swing", "retirement"];

const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** The file shipped with the repository, which is nobody's portfolio. */
const isExample = (path: string) => /example/i.test(fileName(path));

/** What portfolio heat is measured against; the server applies the limit. */
const HEAT_LIMIT = 0.06;

const fileName = (path: string) => path.split("/").pop() ?? path;

/** `sector_limit_reached` reads as a sentence; the raw token does not. */
const humanise = (s: string) => s.replace(/_/g, " ");

/**
 * The controls the plan reports as not armed, by what they do. The class or
 * check name stays beside it in small type, for whoever goes to the code.
 */
const CONTROLS: Record<string, string> = {
  PyramidRule: "Limit on adding to a position",
  DrawdownHaltRule: "Stop trading after a fall",
  DrawdownScaleRule: "Smaller trades after a fall",
  DailyLossRule: "Daily loss limit",
  SectorExposureRule: "Sector limit on holdings already owned",
  trailing_stop: "Trailing stop",
  insufficient_cash_veto: "Not-enough-cash check",
};

export function PlanView() {
  const { data, error, loading } = useAsync(getPlan, []);

  if (loading) return <Spinner label="Working out the plan" />;
  if (error) {
    return (
      <>
        <PageHeader
          title="What-if plan"
          subtitle="What the rules would do with a portfolio you write down."
        />
        <Unresolved what="The plan" reason={error.message} />
      </>
    );
  }
  if (!data) return <Empty>Nothing to show.</Empty>;

  if (!data.available) {
    return (
      <>
        <PageHeader title="What-if plan" subtitle={fileName(data.declaration)} />
        <Unresolved
          what="The declared portfolios"
          reason={data.note ?? "The declaration could not be read."}
        />
      </>
    );
  }

  const horizons = [...data.portfolios].sort(
    (a, b) => ORDER.indexOf(a.mandate) - ORDER.indexOf(b.mandate),
  );
  return (
    <>
      <PageHeader
        title="What-if plan"
        subtitle={
          <>
            What the rules would do with a portfolio you write down. Separate from the practice
            portfolio on Today, and nothing here places an order.
          </>
        }
      />
      <p className="plan__file">
        {isExample(data.declaration)
          ? "These are the example holdings that come with TradeIt, not yours. To plan your own, copy "
          : "The holdings are written in "}
        <code>{fileName(data.declaration)}</code>
        {isExample(data.declaration)
          ? ", edit it, and start the dashboard with --declaration and its path."
          : "."}
      </p>

      <div className="plan__columns">
        {horizons.map((horizon) => (
          <Horizon key={horizon.mandate} horizon={horizon} />
        ))}
      </div>
    </>
  );
}

function Horizon({ horizon }: { horizon: PlanHorizon }) {
  if (!horizon.available || !horizon.plan) {
    return (
      <div className="plan__column">
        <h2 className="plan__mandate">{title(horizon.mandate)}</h2>
        {/* It keeps its reason rather than vanishing. A horizon simply absent
            from the page could not be told from one nobody declared. */}
        <Unresolved
          what={`${title(horizon.mandate)} cannot be planned`}
          reason={horizon.note ?? "No reason was given."}
        />
      </div>
    );
  }
  const plan = horizon.plan;
  const unresolved = horizon.loaded?.unresolved ?? [];

  return (
    <div className="plan__column">
      <h2 className="plan__mandate">
        {title(horizon.mandate)}
        {/* A plan is as old as the close it was made on, not as the request
            that worked it out, so that is the date it carries. */}
        <span className="plan__session">planned on the {plainDay(plan.session_date)} close</span>
        <Age sessions={horizon.sessions_behind} />
      </h2>

      <Finding says={outcome(plan)}>
        {(plan.would_buy.length === 0 || plan.would_sell.length === 0) && (
          <p>
            {plan.would_buy.length === 0 &&
              (plan.candidates_considered === 0
                ? "No stock gave a buy signal at that close."
                : plan.candidates_considered === 1
                  ? "1 stock gave a buy signal, and it was refused or declined."
                  : `${plan.candidates_considered} stocks gave a buy signal, and each was refused or declined.`)}{" "}
            {plan.would_sell.length === 0 && "No stop was hit and nothing else called for a sale."}
          </p>
        )}
      </Finding>

      <StatRow>
        <Stat label="Value" value={<Figure value={plan.equity} kind="money" />} />
        <Stat
          label="Cash"
          value={<Figure value={plan.cash} kind="money" />}
          context={`${formatFigure(plan.cash / plan.equity, "percent", 1)} not invested`}
        />
        <Stat
          label="At risk if every stop is hit"
          // Above its limit this is the reason trades are being refused, so
          // it is the number that explains the rest of the column.
          value={formatFigure(plan.heat, "percent", 2)}
          tone={plan.heat > HEAT_LIMIT ? "warning" : "neutral"}
          context={
            plan.heat > HEAT_LIMIT
              ? "over the 6% limit, so new purchases are refused"
              : "under the 6% limit"
          }
        />
      </StatRow>

      {plan.would_buy.length > 0 && (
        <Card title="Would buy" count={plan.would_buy.length}>
          <TableScroller>
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th className="r">Qty</th>
                  <th className="r">Entry</th>
                  <th className="r">Stop</th>
                  <th className="r">Risk</th>
                  <th className="r">Weight</th>
                  <th>Sized by</th>
                </tr>
              </thead>
              <tbody>
                {plan.would_buy.map((entry) => (
                  <tr key={entry.instrument_id}>
                    <td className="plan__name">{entry.reference}</td>
                    <td className="r">
                      <Figure value={entry.quantity} kind="quantity" />
                    </td>
                    <td className="r">
                      <Figure value={entry.entry_price} kind="money" />
                    </td>
                    <td className="r">
                      <Figure value={entry.stop_price} kind="money" />
                    </td>
                    <td className="r">
                      <Figure value={entry.risk_amount} kind="money" />
                      <span className="plan__dim">
                        {" "}
                        {formatFigure(entry.risk_fraction, "percent", 2)}
                      </span>
                    </td>
                    <td className="r">{formatFigure(entry.weight, "percent", 1)}</td>
                    {/* "We bought less than we wanted" and "we bought what we
                        wanted" are different facts, and only this says which. */}
                    <td className="plan__dim">{humanise(entry.binding_constraint)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroller>
        </Card>
      )}

      {plan.would_sell.length > 0 && (
        <Card title="Would sell" count={plan.would_sell.length}>
        {plan.would_sell.map((exit) => (
          <div className="plan__row" key={exit.instrument_id}>
            <span className="plan__name">{exit.reference}</span>
            <Pill tone="warning">{humanise(exit.reason)}</Pill>
            <span className="plan__dim">
              {formatFigure(exit.fraction, "percent", 0)} of it. {exit.detail}
            </span>
          </div>
        ))}
        </Card>
      )}

      {/* The section that makes the rest checkable. */}
      <Section
        title="Refused"
        count={plan.refused.length}
        empty="Nothing was refused: no stock with a buy signal hit a limit."
      >
        {plan.refused.map((refusal) => (
          <div className="plan__refusal" key={refusal.instrument_id}>
            <div className="plan__row">
              <span className="plan__name">{refusal.reference}</span>
              {/* Every limit that bound it. One would make a second binding
                  limit look slack. */}
              {refusal.reasons.map((reason) => (
                <Pill key={reason} tone="critical">
                  {reasonText(reason)}
                </Pill>
              ))}
            </div>
            {/* The rank is what the limit cost; the raw scores behind it are
                one click away rather than read as if they meant something on
                their own ("fit 0.5155, total 0.2092"). */}
            <details className="plan__dim">
              <summary>Would have ranked number {refusal.standing}</summary>
              {refusal.detail}
            </details>
          </div>
        ))}
      </Section>

      {plan.declined.length > 0 && (
        <Section title="Declined by risk" count={plan.declined.length} empty="">
          {plan.declined.map((entry) => (
            <div className="plan__row" key={entry.instrument_id}>
              <span className="plan__name">{entry.reference}</span>
              <Pill tone="warning">{humanise(entry.declined_by ?? "risk")}</Pill>
              <span className="plan__dim">{entry.detail}</span>
            </div>
          ))}
        </Section>
      )}

      <Section
        title="Holds"
        count={plan.holdings.length}
        empty="No holdings."
      >
        {plan.holdings.length > 0 && (
          <>
          <div className="plan__wide">
          <TableScroller>
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th className="r">Qty</th>
                  <th className="r">Entry</th>
                  <th className="r">Now</th>
                  <th className="r">Stop</th>
                  <th className="r">Value</th>
                  <th className="r">At risk</th>
                  <th className="r">Weight</th>
                </tr>
              </thead>
              <tbody>
                {plan.holdings.map((holding) => (
                  <tr key={holding.instrument_id}>
                    <td className="plan__name">{holding.reference}</td>
                    <td className="r">
                      <Figure value={holding.quantity} kind="quantity" />
                    </td>
                    <td className="r">
                      <Figure value={holding.average_entry_price} kind="money" />
                    </td>
                    <td className="r">
                      <Figure value={holding.last_price} kind="money" />
                    </td>
                    {/* A null stop is rendered as an em dash by `Figure`, never
                        as 0 — a stop at zero is unlimited risk, and an absent
                        stop is a position this system will not hold. */}
                    <td className="r">
                      <Figure value={holding.stop_price} kind="money" />
                    </td>
                    <td className="r">
                      <Figure value={holding.market_value} kind="money" />
                    </td>
                    {/* What is lost if the stop is hit. This is the quantity
                        portfolio heat sums, so it is the column that explains
                        why an entry was refused. */}
                    <td className="r">
                      <Figure value={holding.open_risk} kind="money" />
                    </td>
                    <td className="r">{formatFigure(holding.weight, "percent", 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroller>
          </div>
          <HoldingsNarrow holdings={plan.holdings} />
          </>
        )}
      </Section>

      {unresolved.length > 0 && (
        <Caution title="Stocks left out of this plan">
          {unresolved.join(", ")} could not be matched to a company in the research data, so{" "}
          {unresolved.length === 1 ? "it was" : "they were"} not considered. The
          plan covers fewer stocks than the file lists.
        </Caution>
      )}

      {(horizon.loaded?.carried.length ?? 0) > 0 && (
        <Caution title="Marked at an older close">
          {horizon.loaded!.carried
            .map((c) => `${c.reference} (${c.session})`)
            .join(", ")}{" "}
          did not trade at this close, so {horizon.loaded!.carried.length === 1
            ? "its"
            : "their"}{" "}
          last known price is used. That cannot set off a stop that was not
          already hit, but the amount at risk is measured against it.
        </Caution>
      )}

      {plan.not_armed.length > 0 && (
        <Card title="Safety rules not active" count={plan.not_armed.length}>
          <p className="plan__dim plan__lede">
            These rules exist but cannot fire in this plan.
          </p>
          <ul className="plan__absent">
            {plan.not_armed.map((control) => (
              <li key={control.name}>
                <strong>{CONTROLS[control.name] ?? control.name}</strong>
                <span className="plan__dim">{offReason(control.reason)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {/* Beside the numbers, never in a footnote: a figure on a screen is
          acted on, and a document is not. */}
      <Provenance lines={plan.caveats} summary="What this plan is worth" />

      {horizon.loaded && (
        <Provenance
          lines={[
            `${horizon.loaded.sessions_loaded} sessions and ${horizon.loaded.bars_loaded} bars loaded in ${horizon.loaded.seconds}s`,
            ...(horizon.declared.note ? [`the file's own note: ${horizon.declared.note}`] : []),
            ...(plan.not_armed.length > 0
              ? [`the rules that cannot fire, by their names in the code: ${plan.not_armed.map((c) => c.name).join(", ")}`]
              : []),
            `${horizon.declared.universe_size} declared, ${horizon.loaded.sectors_classified} classified by sector`,
            `${horizon.loaded.correlation_pairs} correlation pairs measured, ${horizon.loaded.correlation_over_limit} over the limit — the rule refuses an unmeasured pair rather than assuming independence`,
            `${horizon.declared.fast}/${horizon.declared.slow} moving-average crossover, ${formatFigure(horizon.declared.stop_pct, "percent", 0)} stop`,
            `setup score normalised against a declared [${horizon.declared.score_range.lower}, ${horizon.declared.score_range.upper}] — the raw spread is not a score`,
            `holdings written in the file, not read from the practice portfolio`,
          ]}
          summary="How this plan was made"
        />
      )}
    </div>
  );
}

/** What the plan comes to, in one sentence, naming the stocks. */
function outcome(plan: Plan): string {
  const names = (rows: { reference: string }[]) => {
    const all = rows.map((r) => r.reference);
    if (all.length > 4) return `${all.length} stocks`;
    return all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all.at(-1)}` : all[0]!;
  };
  const turnedDown = [...plan.refused, ...plan.declined];
  const buy = plan.would_buy.length > 0 ? `buy ${names(plan.would_buy)}` : "buy nothing";
  const sell = plan.would_sell.length > 0 ? `sell ${names(plan.would_sell)}` : "sell nothing";
  return turnedDown.length > 0
    ? `It would ${buy}, ${sell}, and turn down ${names(turnedDown)}.`
    : `It would ${buy} and ${sell}.`;
}

/** "not installed — trading does not…" without the part the heading already says. */
function offReason(text: string): string {
  const plain = withoutRefs(text)
    .replace(/^not installed\s*(?:—|--)\s*/i, "")
    .replace(/\s*\([A-Z][A-Z0-9_]+_\d{4}-\d{2}-\d{2}\)/g, "");
  return `${plain.charAt(0).toUpperCase()}${plain.slice(1)}`;
}

/** Two lines a holding on a phone, where the table pushed four columns off the edge. */
function HoldingsNarrow({ holdings }: { holdings: PlanHolding[] }) {
  return (
    <ul className="plan__narrow" aria-label="Holdings">
      {holdings.map((h) => (
        <li key={h.instrument_id}>
          <div className="plan__line">
            <span className="plan__name">{h.reference}</span>
            <span className="num">{formatFigure(h.market_value, "money")}</span>
          </div>
          <div className="plan__dim">
            {formatFigure(h.quantity, "quantity")} shares, now {formatFigure(h.last_price, "money")},
            stop {formatFigure(h.stop_price, "money")}, at risk {formatFigure(h.open_risk, "money")}
          </div>
        </li>
      ))}
    </ul>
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
    <Card title={heading} count={count}>
      {count === 0 ? <p className="plan__dim">{empty}</p> : children}
    </Card>
  );
}
