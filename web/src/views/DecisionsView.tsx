import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Caution, Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import { Card, Finding, PageHeader, Spinner, TableScroller } from "@/components/Primitives";
import {
  getInstruments,
  getPanel,
  getSession,
  getSessions,
  type InstrumentRow,
  type SessionDetail,
  type SessionSummary,
} from "@/lib/api";
import { plainDay, sessionDay } from "@/lib/dates";
import { idleReason } from "@/lib/plain";
import { reasonText, saleText } from "@/lib/reasons";
import { useAsync } from "@/lib/useAsync";
import "./DecisionsView.css";

/**
 * **What a backtest did, a day or a stock at a time.**
 *
 * Until 2026-12-15 this was two screens. "Decisions" showed one day as four
 * tables (scores, orders, executions, journal), so learning what happened to
 * one stock meant matching an id like #3341 across all four; "Horizons"
 * showed one stock's scores. They read one record, so they are one screen,
 * and a day reads as a list of stocks with what became of each.
 *
 * **A stock with nothing recorded about it says that.** The old screen put a
 * red box over every session: "cannot be walked end to end ... no record of:
 * executions". It was wrong on all of them -- an order decided at one close
 * fills at the next open, and the screen looked for fills on the day of the
 * decision. Each order now carries the fill it got. What is still genuinely
 * silent is said on the stock's own line, which is where the question is.
 *
 * The practice portfolio's decisions are not here: Ask explains those.
 */
const header = (
  <PageHeader
    title="Past decisions"
    subtitle={
      <>
        What a backtest bought, sold and passed on. For the practice portfolio, use{" "}
        <Link to="/ask">Ask</Link>.
      </>
    }
  />
);

export function DecisionsView() {
  const [params, setParams] = useSearchParams();
  const byStock = params.get("by") === "stock" || params.has("stock");
  // Following a stock to a day, or a day to a stock, is a new page to read
  // even though the address only changes after the question mark.
  const shown = params.toString();
  useEffect(() => {
    // Braced, not returned: newer Chrome hands back a promise from scrollTo,
    // and React calls whatever an effect returns as its cleanup -- so leaving
    // this screen crashed the next one (found in the browser, 2026-12-15).
    window.scrollTo(0, 0);
  }, [shown]);
  return (
    <>
      {header}
      <div className="dec__switch" role="group" aria-label="Look up by">
        <button type="button" aria-pressed={!byStock} onClick={() => setParams({})}>
          By day
        </button>
        <button type="button" aria-pressed={byStock} onClick={() => setParams({ by: "stock" })}>
          By stock
        </button>
      </div>
      {byStock ? <ByStock /> : <ByDay />}
    </>
  );
}

/** A stock with no ticker on file keeps its id, rather than a guessed name. */
const nameOf = (row: { ticker: string | null; instrument_id: number }) =>
  row.ticker ?? `Stock #${row.instrument_id}`;

/* ---- by day ------------------------------------------------------------ */

function ByDay() {
  const list = useAsync(getSessions, []);
  const [params, setParams] = useSearchParams();
  const sessions = list.data?.sessions ?? [];
  const picked = params.get("day") ?? sessions[0]?.session_date ?? null;
  const detail = useAsync(
    () => (picked ? getSession(picked) : Promise.resolve(null)),
    [picked],
  );

  if (list.loading) return <Spinner label="Reading the backtest's days" />;
  if (list.error) return <Unresolved what="The list of days" reason={list.error.message} />;
  if (sessions.length === 0) {
    return (
      <Unresolved what="Past decisions" reason="The file this dashboard is reading records none." />
    );
  }

  const at = sessions.findIndex((s) => s.session_date === picked);
  const go = (s: SessionSummary | undefined) => s && setParams({ day: s.session_date });
  const years = [...new Set(sessions.map((s) => s.session_date.slice(0, 4)))];

  return (
    <>
      <div className="dec__pick">
        {/* Newest first in the list, so "earlier" is the next one along. */}
        <button type="button" disabled={at < 0 || at >= sessions.length - 1} onClick={() => go(sessions[at + 1])}>
          Earlier
        </button>
        <select
          value={picked ?? ""}
          onChange={(e) => setParams({ day: e.target.value })}
          aria-label="Day"
        >
          {/* A day reached by its address that is not on the list still shows
              as itself, rather than as the first day in the menu. */}
          {at < 0 && picked && <option value={picked}>{sessionDay(picked)}</option>}
          {years.map((year) => (
            <optgroup key={year} label={year}>
              {sessions
                .filter((s) => s.session_date.startsWith(year))
                .map((s) => (
                  <option key={s.session_date} value={s.session_date}>
                    {sessionDay(s.session_date)}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        <button type="button" disabled={at <= 0} onClick={() => go(sessions[at - 1])}>
          Later
        </button>
        <span className="dec__dim">
          {formatFigure(sessions.length, "count")} days with a buy signal
        </span>
      </div>
      {detail.loading && <Spinner label="Reading the day" />}
      {detail.error && <Unresolved what="This day" reason={detail.error.message} />}
      {detail.data && !detail.loading && <Day session={detail.data} />}
    </>
  );
}

type Order = SessionDetail["orders"][number];

/** An order the rules placed to open a position, by what the record calls it. */
const opens = (order: Order) =>
  order.intent === "entry" || (order.side === "buy" && order.intent === null);

function Day({ session }: { session: SessionDetail }) {
  const buys = session.orders.filter(opens);
  const sales = session.orders.filter((o) => !opens(o));
  const signals = session.scores;
  const bought = signals.filter((s) => buys.some((b) => b.instrument_id === s.instrument_id));
  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  return (
    <>
      <Finding
        says={
          signals.length === 0
            ? `No stock gave a buy signal at the ${plainDay(session.session_date)} close.`
            : `${plural(signals.length, "stock")} gave a buy signal at the ${plainDay(session.session_date)} close, and the backtest ${tally(bought.length, signals.length)}.`
        }
      >
        {sales.length > 0 && <p>It decided {plural(sales.length, "sale")} that day.</p>}
      </Finding>

      {signals.length > 0 && <Card title="Buy signals" count={signals.length}>
        <ul className="dec__list">
          {signals.map((s) => {
            const order = buys.find((b) => b.instrument_id === s.instrument_id);
            const refusals = session.refused.filter((r) => r.instrument_id === s.instrument_id);
            return (
              <li key={s.instrument_id}>
                <Link className="dec__name" to={`/decisions?stock=${s.instrument_id}`}>
                  {nameOf(s)}
                </Link>
                <span className="dec__what">
                  {order
                    ? `Bought ${orderText(order, session.session_date)}`
                    : refusals.length > 0
                      ? `Passed over. ${[...new Set(refusals.map((r) => reasonText(r.reason)))].join("; ")}.`
                      : "No order and no refusal recorded, so why it was not bought is unknown."}
                </span>
                <span className="dec__dim">{strength(s.components)}</span>
              </li>
            );
          })}
        </ul>
      </Card>}

      {sales.length > 0 && (
        <Card title="Sales" count={sales.length}>
          <ul className="dec__list">
            {sales.map((o) => (
              <li key={o.client_order_id}>
                <Link className="dec__name" to={`/decisions?stock=${o.instrument_id}`}>
                  {nameOf(o)}
                </Link>
                <span className="dec__what">Sold {orderText(o, session.session_date)}</span>
                <span className="dec__dim">{saleText(o.intent)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

function tally(bought: number, signalled: number): string {
  if (signalled === 1) return bought === 1 ? "bought it" : "did not buy it";
  if (bought === 0) return "bought none of them";
  return bought === signalled ? "bought them all" : `bought ${bought} of them`;
}

/** "77 shares at $43.10 on Mon 30 Dec 2019", or that no fill is on file. */
function orderText(order: Order, decided: string): string {
  // Exact, not "1.02K": a share count in a sentence has no column to fit.
  const shares = `${formatFigure(Number(order.quantity), "count")} shares`;
  const first = order.fills[0];
  if (!first) return `${shares}: ordered, with no fill recorded.`;
  const quantity = order.fills.reduce((sum, f) => sum + Number(f.quantity), 0);
  const paid = order.fills.reduce((sum, f) => sum + Number(f.quantity) * Number(f.price), 0);
  const price = quantity > 0 ? paid / quantity : Number(first.price);
  const when = first.session_date === decided ? "the same day" : sessionDay(first.session_date);
  const part =
    quantity < Number(order.quantity)
      ? `${formatFigure(quantity, "count")} of ${shares}`
      : shares;
  return `${part} at $${price.toFixed(2)}, ${when}.`;
}

/**
 * How strong the signal was, in what it measures. `ma_spread` is the only
 * component any record holds: how far the 50-day average stood above the
 * 200-day. Another one is shown by its recorded name and value, never guessed
 * at; a non-zero value never rounds to zero.
 */
function strength(components: Record<string, number>): string {
  return Object.entries(components)
    .map(([name, value]) => {
      if (name !== "ma_spread") return `${name.replace(/_/g, " ")} ${formatFigure(value, "score")}`;
      const percent = value !== 0 && Math.abs(value) < 0.00005 ? "less than 0.01%" : formatFigure(value, "percent", 2);
      return `50-day average ${percent} above the 200-day`;
    })
    .join(", ");
}

/* ---- by stock ---------------------------------------------------------- */

/** Day, Swing, Retirement: fixed order, and nothing is computed across them. */
const ORDER = ["day", "swing", "retirement", "unrecorded"];

const horizonName = (key: string) =>
  key === "unrecorded" ? "Horizon not recorded" : `${key.charAt(0).toUpperCase()}${key.slice(1)}`;

function ByStock() {
  const list = useAsync(getInstruments, []);
  const [params, setParams] = useSearchParams();
  const stocks = list.data?.instruments ?? [];
  const picked = Number(params.get("stock")) || stocks[0]?.instrument_id || null;
  const panel = useAsync(
    () => (picked === null ? Promise.resolve(null) : getPanel(picked)),
    [picked],
  );

  if (list.loading) return <Spinner label="Reading the backtest's stocks" />;
  if (list.error) return <Unresolved what="The list of stocks" reason={list.error.message} />;
  if (stocks.length === 0) {
    return (
      <Unresolved what="Past signals" reason="The file this dashboard is reading records none." />
    );
  }

  const label = (i: InstrumentRow) => nameOf(i);
  const sorted = [...stocks].sort((a, b) => label(a).localeCompare(label(b)));
  const stock = stocks.find((i) => i.instrument_id === picked);
  const data = panel.data;
  const rank = (name: string) => (ORDER.indexOf(name) + ORDER.length + 1) % (ORDER.length + 1);
  const present = data ? Object.keys(data.horizons).sort((a, b) => rank(a) - rank(b)) : [];

  return (
    <>
      <div className="dec__pick">
        <select
          value={picked ?? ""}
          onChange={(e) => setParams({ stock: e.target.value })}
          aria-label="Stock"
        >
          {sorted.map((i) => (
            <option key={i.instrument_id} value={i.instrument_id}>
              {label(i)}
            </option>
          ))}
        </select>
        <span className="dec__dim">{stocks.length} stocks with a buy signal</span>
      </div>

      {panel.loading && <Spinner label="Reading the stock" />}
      {panel.error && <Unresolved what="This stock" reason={panel.error.message} />}

      {stock && data && !panel.loading && (
        <>
          <Finding
            says={`${label(stock)} gave ${stock.scores} buy signal${stock.scores === 1 ? "" : "s"} between ${plainDay(stock.first_session)} and ${plainDay(stock.last_session)}.`}
          />
          {/* Never a ticker the record does not hold: a blank would read as
              "this stock has none", and the truth is nobody wrote one down. */}
          {stock.ticker_note && <Caution title="Ticker not recorded">{stock.ticker_note}</Caution>}
          {data.horizons_not_recorded && (
            <Caution title="This file does not say which horizon a signal was for">
              {data.horizons_not_recorded}
            </Caution>
          )}

          {/* One card per horizon, never merged: the same stock may be worth
              buying at one and not at another. */}
          {present.map((name) => (
            <Card key={name} title={horizonName(name)} count={data.horizons[name]!.length}>
              <TableScroller>
                <table>
                  <thead>
                    <tr>
                      <th>Signalled at the close of</th>
                      <th>How strong</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.horizons[name]!.map((r) => (
                      <tr key={r.session_date}>
                        <td>
                          <Link className="dec__day" to={`/decisions?day=${r.session_date}`}>
                            {sessionDay(r.session_date)}
                          </Link>
                        </td>
                        <td className="dec__dim">{strength(r.components)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroller>
            </Card>
          ))}

          {/* Absent with a reason, never an empty list: an empty list reads
              as "looked and found nothing", and these were never looked at. */}
          {ORDER.filter((name) => name in data.absent).map((name) => (
            <p className="dec__absent" key={name}>
              <strong>{horizonName(name)}</strong> Not tested in this file.{" "}
              {idleReason(data.absent[name]!)}.
            </p>
          ))}
        </>
      )}
    </>
  );
}
