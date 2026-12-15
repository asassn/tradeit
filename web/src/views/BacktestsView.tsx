import { useState } from "react";
import { Link } from "react-router-dom";
import { Caution, Provenance, Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import {
  Card,
  Finding,
  PageHeader,
  Spinner,
  Stat,
  StatRow,
  TableScroller,
} from "@/components/Primitives";
import {
  getRuns,
  getWalkForward,
  type Run,
  type WalkForward,
  type WalkForwardWindow,
} from "@/lib/api";
import { plainDay } from "@/lib/dates";
import { strategyName, withoutRefs } from "@/lib/plain";
import { useAsync } from "@/lib/useAsync";
import "./BacktestsView.css";

/**
 * **How the rules did on past prices: year by year, then over the whole
 * period.** Until 2026-12-15 these were two screens, "Strategy runs" and
 * "Walk-forward", and the second was empty whenever the dashboard served the
 * record the first one needed.
 *
 * **The count leads and the mean never stands alone** (ADR-0038). What a test
 * kept divides its year's return by the return of the years before, so years
 * that barely made money produce enormous ratios: on the record of 6 December
 * 2026 the mean reads 38.69 and the median 1.76, while ten of twenty-three
 * tests lost money. The mean is in the folded notes with that explanation
 * beside it, and nowhere else.
 *
 * **The tests are not as many as they look.** Each calendar year is tested
 * twice, once against every year before it and once against the three before
 * it, and the two readings are nearly the same number. The sentence under the
 * finding says how many separate years there are, counted from the windows.
 */
const PAGE = (
  <PageHeader
    title="Backtests"
    subtitle="How the strategy's rules would have done on past prices. Past results, not a forecast."
  />
);

export function BacktestsView() {
  const runs = useAsync(getRuns, []);
  const yearly = useAsync(getWalkForward, []);

  if (runs.loading || yearly.loading) return <Spinner label="Reading the backtests" />;

  const whole = (runs.data ?? []).filter((r) => !isWindow(r.name));
  return (
    <>
      {PAGE}
      {yearly.error ? (
        <Unresolved what="The yearly tests" reason={yearly.error.message} />
      ) : (
        yearly.data && <Yearly data={yearly.data} />
      )}

      {runs.error ? (
        <Unresolved what="The whole-period run" reason={runs.error.message} />
      ) : whole.length === 0 ? (
        <Unresolved
          what="A whole-period run"
          reason="The decision record this dashboard is reading holds none."
        />
      ) : (
        whole.map((run) => <WholePeriod run={run} key={run.id} />)
      )}
    </>
  );
}

/** A yearly test's two halves are separate runs whose names end -is and -oos. */
const isWindow = (name: string) => /-(is|oos)$/.test(name);

/* ---- year by year ------------------------------------------------------ */

type Scheme = "anchored" | "rolling";

interface Year {
  year: string;
  tests: Partial<Record<Scheme, WalkForwardWindow>>;
}

const SCHEMES: { id: Scheme; name: string }[] = [
  { id: "anchored", name: "Compared with every year before it" },
  { id: "rolling", name: "Compared with the three years before it" },
];

function byYear(windows: WalkForwardWindow[]): Year[] {
  const years = new Map<string, Year>();
  for (const w of windows) {
    const scheme = SCHEMES.find((s) => w.window.includes(`-${s.id}-`));
    if (!scheme) continue;
    const year = w.out_of_sample.start.slice(0, 4);
    const entry = years.get(year) ?? { year, tests: {} };
    entry.tests[scheme.id] = w;
    years.set(year, entry);
  }
  return [...years.values()].sort((a, b) => a.year.localeCompare(b.year));
}

const signed = (v: number | null) =>
  v === null ? formatFigure(v, "percent") : `${v > 0 ? "+" : ""}${formatFigure(v, "percent", 1)}`;

function Yearly({ data }: { data: WalkForward }) {
  if (data.window_count === 0) {
    return (
      <Unresolved
        what="The yearly tests"
        reason={
          "The file this dashboard is reading holds no year-by-year tests. They are " +
          "recorded in a file of their own; start the dashboard with --walkforward and " +
          "the path to it."
        }
      />
    );
  }
  const years = byYear(data.windows);
  const twice = data.window_count > years.length;
  const halves = data.unpaired.filter((name) => name.includes("(only the"));
  return (
    <>
      <Finding
        says={
          <>
            {data.windows_clearing_bar ?? 0} of {data.resolved_count} yearly tests kept at least
            half of what the rules had been earning before.
          </>
        }
      >
        {twice && years.length > 0 && (
          <p>
            The tests cover only {years.length} separate years,{" "}
            {data.window_count === years.length * 2 ? "each tested twice" : "some tested twice"}, so
            they are less evidence than their number suggests.
          </p>
        )}
      </Finding>

      {years.length > 0 && <YearChart years={years} />}

      <StatRow>
        <Stat
          label="Kept at least half"
          value={`${data.windows_clearing_bar ?? 0} of ${data.resolved_count}`}
          context="tests that had earlier gains to compare with"
        />
        <Stat
          label="Lost money in the test year"
          value={`${data.windows_negative ?? 0} of ${data.resolved_count}`}
          context="after making money in the years before"
        />
        <Stat
          label="Nothing to keep"
          value={formatFigure(data.unresolved_count, "count")}
          context="the rules had lost money before, so no share can be worked out"
        />
      </StatRow>

      {halves.length > 0 && (
        <Caution title="Tests with one half missing">
          {halves.join(", ")}. Each needs both its earlier years and its test year, so these are
          left out of the count.
        </Caution>
      )}

      <details className="bt__all">
        <summary>All {data.window_count} tests as a table</summary>
        <AllTests windows={data.windows} />
      </details>
      <Provenance
        summary="How the yearly tests are judged"
        lines={[
          withoutRefs(data.note),
          ...(data.median_edge_retained !== null
            ? [`The middle test kept ${formatFigure(data.median_edge_retained, "ratio")} of the earlier return.`]
            : []),
          ...(data.distribution_note ? [data.distribution_note] : []),
          `Where the bar of ${formatFigure(data.bar, "ratio")} comes from: ${data.bar_citation.replace(/\*\*|`/g, "")}`,
        ]}
      />
    </>
  );
}

/**
 * **The one drawn element.** Each year's return as a pair of bars either side
 * of a zero line, in the portfolio's chart colour: the rules made money in
 * some years and lost it in others, and a ratio table hid which. Both bars in
 * one colour at two strengths, because they are one strategy read two ways,
 * and never green or red: a bar's side of the line already says which it was.
 *
 * Pressing a year reads it out below. It opens on the worst one, which is the
 * year somebody deciding whether to trust the rules most needs to see.
 */
function YearChart({ years }: { years: Year[] }) {
  const returnOf = (y: Year, id: Scheme) => y.tests[id]?.out_of_sample.cagr ?? null;
  const all = years.flatMap((y) => SCHEMES.map((s) => returnOf(y, s.id) ?? 0));
  const top = Math.max(0, ...all);
  const bottom = Math.min(0, ...all);
  const span = top - bottom || 1;
  const zero = (top / span) * 100;
  const worst = years.reduce((a, b) =>
    Math.min(...SCHEMES.map((s) => returnOf(b, s.id) ?? Infinity)) <
    Math.min(...SCHEMES.map((s) => returnOf(a, s.id) ?? Infinity))
      ? b
      : a,
  );
  const [picked, setPicked] = useState(worst.year);
  const chosen = years.find((y) => y.year === picked) ?? worst;

  return (
    <figure className="bt__chart">
      <figcaption className="bt__legend">
        <span>The return in each year</span>
        {SCHEMES.map((s) => (
          <span key={s.id}>
            <span className={`bt__key bt__key--${s.id}`} /> {s.name}
          </span>
        ))}
      </figcaption>
      <div className="bt__plot">
        <div className="bt__axis" aria-hidden="true">
          <span style={{ top: 0 }}>{signed(top)}</span>
          <span style={{ top: `${zero}%` }}>0%</span>
          {bottom < 0 && <span style={{ top: "100%" }}>{signed(bottom)}</span>}
        </div>
        <div className="bt__years">
          <span className="bt__zero" style={{ top: `${zero}%` }} aria-hidden="true" />
          {years.map((y) => (
            <button
              type="button"
              key={y.year}
              className="bt__year"
              aria-pressed={y.year === chosen.year}
              aria-label={`${y.year}: ${SCHEMES.map((s) => returnOf(y, s.id))
                .filter((v) => v !== null)
                .map(signed)
                .join(" and ")}`}
              onClick={() => setPicked(y.year)}
            >
              {SCHEMES.map((s) => {
                const v = returnOf(y, s.id);
                const height = (Math.abs(v ?? 0) / span) * 100;
                return (
                  <span
                    key={s.id}
                    className={`bt__bar bt__bar--${s.id}`}
                    style={{
                      height: `${height}%`,
                      top: `${(v ?? 0) >= 0 ? zero - height : zero}%`,
                    }}
                  />
                );
              })}
            </button>
          ))}
        </div>
        <div className="bt__labels" aria-hidden="true">
          {years.map((y) => (
            <span key={y.year} className={y.year === chosen.year ? "is-on" : undefined}>
              <span className="bt__century">{y.year.slice(0, 2)}</span>
              {y.year.slice(2)}
            </span>
          ))}
        </div>
      </div>
      <div className="bt__readout" aria-live="polite">
        <strong>{chosen.year}</strong>
        <ul>
          {SCHEMES.map((s) => {
            const w = chosen.tests[s.id];
            return w ? <li key={s.id}>{sentence(w)}</li> : null;
          })}
        </ul>
      </div>
    </figure>
  );
}

function sentence(w: WalkForwardWindow): string {
  const before = `${w.in_sample.start.slice(0, 4)} to ${lastFullYear(w.in_sample.end)}`;
  return `${signed(w.out_of_sample.cagr)} in the year, against ${signed(w.in_sample.cagr)} a year over ${before}: ${kept(w)}.`;
}

/** A span ending on the first sessions of January belongs to the year before. */
function lastFullYear(end: string): string {
  const year = Number(end.slice(0, 4));
  return String(end.slice(5) < "01-15" ? year - 1 : year);
}

function kept(w: WalkForwardWindow): string {
  if (w.clears_bar === null) return "no earlier gain to keep";
  if (w.clears_bar) return "kept at least half";
  return (w.out_of_sample.cagr ?? 0) < 0 ? "lost money" : "kept less than half";
}

function AllTests({ windows }: { windows: WalkForwardWindow[] }) {
  const rows = [...windows].sort((a, b) =>
    a.out_of_sample.start === b.out_of_sample.start
      ? a.window.localeCompare(b.window)
      : a.out_of_sample.start.localeCompare(b.out_of_sample.start),
  );
  return (
    <TableScroller>
      <table>
        <thead>
          <tr>
            <th>Test year starting</th>
            <th className="r">Return</th>
            <th>Years before</th>
            <th className="r">Return a year</th>
            <th className="r">Share kept</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((w) => (
            <tr key={w.window}>
              <td className="num">{plainDay(w.out_of_sample.start)}</td>
              <td className="r">{signed(w.out_of_sample.cagr)}</td>
              <td className="num">
                {w.in_sample.start.slice(0, 4)} to {lastFullYear(w.in_sample.end)}
              </td>
              <td className="r">{signed(w.in_sample.cagr)}</td>
              <td className="r">{formatFigure(w.edge_retained, "ratio")}</td>
              <td>{kept(w)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroller>
  );
}

/* ---- the whole period -------------------------------------------------- */

function WholePeriod({ run }: { run: Run }) {
  const m = run.metrics;
  return (
    <Card
      title={`The whole period, ${run.start.slice(0, 4)} to ${run.end.slice(0, 4)}`}
    >
      <p className="bt__run">
        {strategyName(run.name)}, {plainDay(run.start)} to {plainDay(run.end)}.{" "}
        {run.is_out_of_sample
          ? "These prices were held back as a test."
          : "These prices were not held back as a test, so this is not proof the rules work."}{" "}
        <Link to="/strategies">What it has been compared with</Link>
      </p>
      <StatRow>
        <Stat
          label="Return a year"
          value={`${(m.cagr ?? 0) > 0 ? "+" : ""}${formatFigure(m.cagr, "percent")}`}
        />
        <Stat label="Worst fall" value={formatFigure(m.max_drawdown_pct, "percent", 1)} context="from a peak" />
        <Stat
          label="Trades"
          value={formatFigure(run.trades_recorded, "count")}
          context={
            run.statistically_meaningful
              ? `${formatFigure(m.win_rate, "percent", 0)} made money`
              : "under 30: too few to read anything from"
          }
          tone={run.statistically_meaningful ? "neutral" : "warning"}
        />
        <Stat
          label="Return for the risk taken"
          value={formatFigure(m.sharpe, "ratio")}
          context="Sharpe ratio: 0 is no better than cash"
        />
      </StatRow>
      {/* Surfaced, never silently corrected: the count shown is counted from
          the trade rows, and the stored column is still wrong on disk. */}
      {run.trade_count_disagrees && (
        <Caution title="The file's own trade count is wrong">{run.trade_count_disagrees}</Caution>
      )}
    </Card>
  );
}
