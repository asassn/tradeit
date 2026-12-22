import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Caution, Provenance, Unresolved } from "@/components/Absence";
import { Figure, formatFigure } from "@/components/Figure";
import { BookNews } from "@/components/Announcements";
import { ChangeGroups } from "@/components/Changes";
import { Age } from "@/components/Freshness";
import {
  Card,
  Empty,
  PageHeader,
  Pill,
  Spinner,
  Stat,
  StatRow,
  TableScroller,
} from "@/components/Primitives";
import {
  getPaper,
  type PaperBenchmark,
  type PaperBook,
  type PaperHolding,
  type PaperOrder,
  type PaperRefusal,
  type HoldingsByIndustry,
} from "@/lib/api";
import { longDay, sessionDay } from "@/lib/dates";
import { worstFall } from "@/lib/drawdown";
import { reasonsText } from "@/lib/reasons";
import { industryName, portfolioName, withoutRefs } from "@/lib/plain";
import { useAsync } from "@/lib/useAsync";
import "./PaperView.css";

/**
 * **Today: what the paper book holds, will do at the next open, and refused.**
 * The home screen.
 *
 * Until 2026-11-28 this was "Paper book", and a separate "Today's plan" screen
 * showed a portfolio typed into a file — 100 NVDA, 60 AAPL, as of 14 August —
 * under the word *today*. The plan screen had the right shape (holds, would
 * buy, would sell, refused) and the wrong data; this one had the right data
 * and a ledger's shape. Today is the plan's shape over the recorded book.
 * Rejected: keeping two home screens and labelling them, which leaves the
 * reader to work out which one is theirs.
 *
 * **The return never stands alone.** The research found nothing that beats
 * holding the stocks (ADR-0040), so the book's return sits beside holding
 * every stock it could have picked, and the sentence saying the strategy is
 * unproven sits under the book's name rather than in a footer.
 *
 * **What it refused sits beside what it will do.** A page of purchases alone
 * looks the same whether the limits work or not. A book never recorded at a
 * close says so instead of showing zeros, and a book written before refusals
 * were journalled says they were *not recorded*, which is a different fact
 * from *none*.
 */
export function PaperView() {
  const { data, error, loading } = useAsync(getPaper, []);
  const header = (
    <PageHeader
      title="Today"
      subtitle="How the practice portfolio is doing, what changed at the last close, and what it will do next."
    />
  );

  if (loading) return <Spinner label="Reading the paper book" />;
  if (error) {
    return (
      <>
        {header}
        <Unresolved what="The paper book" reason={error.message} />
      </>
    );
  }
  if (!data || data.portfolios.length === 0) {
    return (
      <>
        {header}
        <Empty>The book holds no portfolio.</Empty>
      </>
    );
  }

  // **One section per horizon, never merged** (ADR-0035): Swing and
  // Retirement answer different questions, so nothing here totals them, and
  // the Retirement yardstick sits beside the portfolio it measures.
  const groups = HORIZONS.map((horizon) => ({
    ...horizon,
    books: data.portfolios.filter((b) => (b.horizon ?? null) === horizon.key),
  })).filter((group) => group.books.length > 0);
  return (
    <>
      {header}
      {groups.map((group) => (
        <section
          key={group.key ?? "other"}
          className="paper__horizon"
          aria-label={group.label}
        >
          {groups.length > 1 && <p className="paper__horizon-label">{group.label}</p>}
          <div className="paper__books">
            {group.books.map((book) => (
              <Book
                key={book.name}
                book={book}
                notRecorded={data.not_recorded}
                caveat={book.caveat ?? data.headline_caveat}
              />
            ))}
          </div>
        </section>
      ))}
      <Provenance lines={data.caveats} summary="What this book is worth" />
    </>
  );
}

/** The API's lower-case note, as a sentence on screen. */
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1) + ".";

const dollars = (value: number) =>
  `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;

/** The horizons Today shows, in order; a book of no known horizon last. */
const HORIZONS: { key: PaperBook["horizon"] | null; label: string }[] = [
  { key: "swing", label: "Swing, days to weeks" },
  { key: "retirement", label: "Retirement, years" },
  { key: null, label: "Other paper books" },
];

/** "swing-paper" is the record's key; a reader is shown what it is. */
const bookTitle = (book: PaperBook) => book.title ?? portfolioName(book.name);

/**
 * **What this is, in two sentences.** Added 2026-12-08: the owner could not
 * tell what the application did after ten seconds in it, and no screen said.
 * Every figure here is the book's own (its starting capital, the stocks it
 * chooses from); none is a description of the code.
 */
function Intro({ book }: { book: PaperBook }) {
  const stocks = book.benchmark?.stocks;
  if (book.about) {
    // A book the API describes says what it does in its own words; the
    // sentence below is the swing book's and would misdescribe any other.
    return (
      <p className="paper__intro">
        {book.about} It uses {dollars(book.initial_capital)} of practice money; nothing
        here places a real order.
      </p>
    );
  }
  // The sentence below describes the swing book's rule. Any other horizon
  // without its own description gets none rather than the wrong one.
  if (book.horizon && book.horizon !== "swing") return null;
  return (
    <p className="paper__intro">
      TradeIt manages this {dollars(book.initial_capital)} portfolio with practice
      money, by fixed rules. After each US market close it checks{" "}
      {stocks ? `${stocks} stocks` : "the stocks it watches"} for its buy signal, sizes each
      purchase so a stop-loss limits what it can lose, and raises the stops as prices rise.
      Nothing here places a real order.
    </p>
  );
}

/**
 * **The scorecard the owner set (ADR-0042): the market's return with
 * smaller losses.** So the first figures are return and worst fall, for the
 * book and for holding every stock it could pick, over the same days -- a
 * comparison, never a verdict, and never worded as beating anything.
 */
function Scorecard({ book }: { book: PaperBook }) {
  const bench = book.benchmark;
  const history = book.equity_history ?? [];
  const ownFall = worstFall(history.map((h) => h.equity));
  const levels = (bench?.history ?? []).map((h) => h.level);
  const benchFall = worstFall(levels);
  const days = history.length;
  const fall = (f: { fall: number } | null) =>
    f === null ? "none" : formatFigure(f.fall, "percent", 1);
  const ownReturn = book.return_since_first_session ?? null;
  const benchReturn = bench?.available ? (bench.return ?? null) : null;
  const ownFallValue = ownFall?.fall ?? 0;
  const benchFallValue = bench?.available ? (benchFall?.fall ?? 0) : null;
  // One scale per measure, shared by both rows, so the bars compare.
  const returnScale = Math.max(Math.abs(ownReturn ?? 0), Math.abs(benchReturn ?? 0));
  const fallScale = Math.max(Math.abs(ownFallValue), Math.abs(benchFallValue ?? 0));
  return (
    <section className="score" aria-label="Scorecard">
      <div className="score__head">
        <h3 className="score__title">{book.first_session ? `Since it started on ${longDay(book.first_session)}` : "Since it started"}</h3>
        <p className="score__aim">
          {book.role === "yardstick"
            ? "It has no aim of its own: it shows what the same stocks do without stop-losses."
            : "The aim: the market's return with smaller losses."}
          {days > 0 && days < 60 && (
            <> {days} trading days is far too few to judge either.</>
          )}
        </p>
      </div>
      <table className="score__table">
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Portfolio</span>
            </th>
            <th scope="col">Return</th>
            <th scope="col">Worst fall</th>
          </tr>
        </thead>
        <tbody>
          <tr className="score__row score__row--own">
            <th scope="row">This portfolio</th>
            <td>
              {signed(ownReturn)}
              <ReturnBar value={ownReturn} scale={returnScale} />
            </td>
            <td>
              {fall(ownFall)}
              <FallBar value={ownFallValue} scale={fallScale} />
            </td>
          </tr>
          <tr className="score__row score__row--held">
            <th scope="row">
              Holding every stock instead
              <span className="score__note">
                {bench?.available
                  ? `${bench.stocks} stocks, equal amounts`
                  : (bench?.note ?? "not computed")}
              </span>
            </th>
            <td>
              {benchReturn !== null ? signed(benchReturn) : "—"}
              <ReturnBar value={benchReturn} scale={returnScale} />
            </td>
            <td>
              {benchFallValue !== null ? fall(benchFall) : "—"}
              <FallBar value={benchFallValue} scale={fallScale} />
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  );
}

/**
 * **The scorecard's bars: the one drawn element on the page meant to be seen
 * before it is read** (visual pass, 2026-12-08). A return runs left or right
 * of a zero mark; a fall runs from zero to the right. Both rows of a measure
 * share one scale, so the lengths compare -- which is the whole point of
 * setting the book beside holding every stock. Decorative to a screen reader:
 * the figure beside each bar is the reading.
 */
function ReturnBar({ value, scale }: { value: number | null; scale: number }) {
  if (value === null || scale === 0) return <span className="score__bar" aria-hidden="true" />;
  const half = (Math.abs(value) / scale) * 50;
  const left = value >= 0 ? 50 : 50 - half;
  return (
    <span className="score__bar score__bar--split" aria-hidden="true">
      <span className="score__fill" style={{ left: `${left}%`, width: `${half}%` }} />
    </span>
  );
}

function FallBar({ value, scale }: { value: number | null; scale: number }) {
  if (value === null || scale === 0) return <span className="score__bar" aria-hidden="true" />;
  return (
    <span className="score__bar" aria-hidden="true">
      <span
        className="score__fill score__fill--fall"
        style={{ left: 0, width: `${(Math.abs(value) / scale) * 100}%` }}
      />
    </span>
  );
}

const signed = (value: number | null | undefined) =>
  value === null || value === undefined
    ? formatFigure(value, "percent")
    : `${value > 0 ? "+" : ""}${formatFigure(value, "percent", 1)}`;

function Book({
  book,
  notRecorded,
  caveat,
}: {
  book: PaperBook;
  notRecorded: string;
  caveat: string;
}) {
  const heading = (
    <div className="paper__head">
      <Intro book={book} />
      <h2 className="paper__title">
        {bookTitle(book)} <Pill tone="neutral">{book.mode === "paper" ? "practice money" : book.mode}</Pill>
        {book.last_session && (
          <span className="paper__dim">prices to {book.last_session}</span>
        )}
        <Age sessions={book.sessions_behind} />
      </h2>
      {/* At the top, beside the name, because the return below is the first
          thing anybody reads. A note, not a warning: orange is kept for a
          limit actually broken, and a caveat shown in it on every page
          stopped meaning anything (docs/UI_OVERHAUL_2026-12-08.md). */}
      {caveat && (
        <p className="paper__caveat">
          {withoutRefs(caveat)}{" "}
          <Link to={book.horizon === "retirement" ? "/strategies?horizon=retirement" : "/strategies"}>
            The strategy and its evidence
          </Link>
        </p>
      )}
    </div>
  );
  if (!book.recorded) {
    return (
      <div className="paper__book">
        {heading}
        {/* Not "unresolved": a book that has not reached its first session
            is waiting, which is a different fact from one that failed. */}
        <Empty>{sentence(book.note ?? "Nothing recorded yet.")}</Empty>
      </div>
    );
  }
  const holdings = book.holdings ?? [];
  const inFlight = book.in_flight ?? [];
  const recent = book.recent_orders ?? [];
  const closed = book.closed ?? [];
  const refused = book.refused ?? [];
  const decisions = book.decisions ?? [];
  const drawdown = book.drawdown_pct ?? null;
  const bench = book.benchmark;
  const changes = book.since_last_close;
  const stops = book.price_exits !== false;
  const lastClose = refused.filter((r) => r.session === book.last_session);
  const earlier = refused.filter((r) => r.session !== book.last_session);

  return (
    <div className="paper__book">
      {heading}

      {(book.sessions_behind ?? 0) > 0 && (
        <Caution title={`Not current: the book's last close is ${book.last_session}`}>
          {book.missed_sessions && book.missed_sessions.length > 0
            ? `Sessions since then not yet recorded: ${book.missed_sessions.join(", ")}. `
            : ""}
          The book advances after the nightly price capture; until it runs, what
          follows is as of {book.last_session}, not today.
        </Caution>
      )}

      <Scorecard book={book} />

      <StatRow>
        <Stat
          label="Value"
          value={<Figure value={book.equity} kind="money" />}
          context={`${signed(book.return_since_first_session)} since ${book.first_session}, from ${dollars(book.initial_capital)}`}
        />
        <Stat
          label="Cash"
          value={<Figure value={book.cash} kind="money" />}
          context={
            book.equity
              ? `${formatFigure((book.cash ?? 0) / book.equity, "percent", 1)} not invested`
              : undefined
          }
        />
        {stops ? (
          <Stat
            label="At risk if every stop is hit"
            value={formatFigure(book.risk?.heat_pct, "percent", 2)}
            tone={(book.risk?.heat_pct ?? 0) > 0.06 ? "warning" : "neutral"}
            context={`of the portfolio, across ${holdings.length} holding${holdings.length === 1 ? "" : "s"}`}
          />
        ) : (
          // Its record holds a stop for every purchase, used only to size it.
          // Shown as a risk limit it would promise a protection it lacks.
          <Stat
            label="Stop-losses"
            value="None"
            context={`on ${holdings.length} holding${holdings.length === 1 ? "" : "s"}: it sells only when their time is up`}
          />
        )}
        <Stat
          label="Fall from its peak"
          // Null is "no peak recorded", not "at the peak".
          value={formatFigure(drawdown, "percent", 2)}
          tone={drawdown !== null && drawdown > 0.1 ? "warning" : "neutral"}
          context={`peak ${formatFigure(book.peak_equity, "money")}`}
        />
      </StatRow>

      {(book.equity_history?.length ?? 0) > 1 && (
        <EquityChart points={book.equity_history!} benchmark={bench} />
      )}

      {/* What differs from the close before: the first thing read each
          morning, so above the holdings. The full account, with the row
          behind every line, is one tap away in Ask. */}
      {changes?.available && changes.previous_session && changes.session && (
        <Card
          title={`Since the ${sessionDay(changes.previous_session, false)} close`}
          action={
            <Link className="paper__link" to={`/ask?${book.horizon === "retirement" ? `portfolio=${book.name}&` : ""}changes=${changes.session}`}>
              With sources, in Ask
            </Link>
          }
        >
          <ChangeGroups changes={changes} limit={5} />
        </Card>
      )}

      {/* The yardstick holds the portfolio's own picks, so its news would be
          the same lines again directly below. */}
      {book.role !== "yardstick" && <BookNews news={book.announcements} />}

      {(book.risk?.limit_breaches.length ?? 0) > 0 && (
        <Caution title="Limits breached at the last close">
          {book.risk!.limit_breaches.join(", ")}
        </Caution>
      )}

      <Section title="Holds" count={holdings.length} empty="Flat — no open position.">
        <Holdings holdings={holdings} stops={stops} />
      </Section>

      {holdings.length > 0 && book.industries?.available && (
        <Industries mix={book.industries} />
      )}

      <Section
        title="At the next open"
        count={inFlight.length}
        empty="Nothing to buy or sell at the next open."
      >
        {inFlight.map((o) => (
          <OrderRow key={o.client_order_id} order={o} stops={stops} upcoming />
        ))}
      </Section>

      {/* Beside what it will do, because a page of purchases alone looks the
          same whether the limits work or not. */}
      {book.refusals_recorded ? (
        <Section
          title="Refused at the last close"
          count={lastClose.length}
          empty={`Nothing refused at the ${book.last_session} close.`}
        >
          <RefusalGroups refusals={lastClose} />
        </Section>
      ) : (
        <Caution title="Not recorded: what the book refused">{notRecorded}</Caution>
      )}

      <h3 className="paper__history">History</h3>

      <Section title="Recent orders" count={recent.length} empty="No order placed yet.">
        {recent.map((o) => (
          <OrderRow key={o.client_order_id} order={o} stops={stops} />
        ))}
      </Section>

      {book.refusals_recorded && earlier.length > 0 && (
        <Section title="Refused earlier" count={earlier.length} empty="">
          <RefusalGroups refusals={earlier} dated />
        </Section>
      )}

      {decisions.length > 0 && (
        <Section title="Each session" count={decisions.length} empty="">
          {decisions.map((d) => (
            <div className="paper__row" key={d.session}>
              <span className="paper__name">{d.session}</span>
              <span className="paper__dim">{d.summary}</span>
            </div>
          ))}
        </Section>
      )}

      {closed.length > 0 && (
        <Section title="Closed" count={book.closed_count ?? closed.length} empty="">
          <ClosedTrades book={book} />
        </Section>
      )}

      <Provenance
        lines={[
          `${book.sessions_recorded} sessions recorded, ${book.first_session} to ${book.last_session}`,
          `$${book.initial_capital.toLocaleString()} paper capital from ${book.inception_date}`,
          book.marks_from
            ? `holdings marked at the last close in the ${book.marks_from}`
            : "no forward record attached, so holdings are not marked",
          book.names_from
            ? "tickers resolved per date from the corpus; an ambiguous one shows its id"
            : "no corpus attached, so instruments show their ids",
          bench?.available
            ? `the comparison: ${bench.note}`
            : `no comparison: ${bench?.note ?? "not computed"}`,
        ]}
        summary="How this was read"
      />
    </div>
  );
}

/**
 * A table on a wide screen; two lines per holding on a phone.
 *
 * On a 375px screen the eight-column table put Gain, At risk and Held past the
 * right edge with nothing to say it scrolled — and Gain is the column a reader
 * looks for first. Both forms are rendered and the stylesheet shows one.
 */
/**
 * Where the holdings sit, by the SEC's broad sector and then each company's
 * own industry. Broad sectors first because they are what the risk checks
 * measure; the industry under each because a sector as wide as Manufacturing
 * hides whether seven holdings are seven drug makers or seven different
 * trades. A share is left blank, never estimated, for a holding with no price.
 */
function Industries({ mix }: { mix: HoldingsByIndustry }) {
  const groups = mix.divisions ?? [];
  return (
    <Card title="By industry" count={groups.length}>
      <ul className="paper__sectors">
        {groups.map((g) => (
          <li key={g.division ?? "none"} className="paper__sector">
            <div className="paper__sectorhead">
              <span className="paper__sectorname">{g.division ?? "No industry code on record"}</span>
              <span className="paper__sectorshare">
                {g.share === null ? "—" : `${Math.round(g.share * 100)}%`}
              </span>
            </div>
            <div className="paper__sectorbar" aria-hidden="true">
              <span style={{ width: `${Math.min(1, g.share ?? 0) * 100}%` }} />
            </div>
            <ul className="paper__sectorholdings">
              {g.holdings.map((h) => (
                <li key={h.instrument_id}>
                  <Link to={`/securities/${h.instrument_id}`}>{h.reference ?? `#${h.instrument_id}`}</Link>{" "}
                  <span className="paper__dim">{industryName(h.industry, h.sic_code ?? undefined)}</span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <p className="paper__dim paper__sectornote">
        Broad sectors are the SEC's divisions, the grouping the risk checks use. Each company's
        industry is the code its own filings state. Shares are of the whole portfolio, cash
        included.
      </p>
    </Card>
  );
}

function Holdings({ holdings, stops }: { holdings: PaperHolding[]; stops: boolean }) {
  return (
    <>
      <div className="paper__wide">
        <TableScroller>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th className="r">Qty</th>
                <th className="r">Entry</th>
                <th className="r">Last</th>
                {stops && <th className="r">Stop</th>}
                <th className="r">Gain</th>
                {stops && <th className="r">At risk</th>}
                <th className="r">Held</th>
              </tr>
            </thead>
            <tbody>
              {holdings.map((h) => (
                <tr key={h.instrument_id}>
                  <td className="paper__name">
                    {h.reference}
                    {h.side === "short" && <> <Pill tone="warning">short</Pill></>}
                  </td>
                  <td className="r"><Figure value={h.quantity} kind="quantity" /></td>
                  <td className="r"><Figure value={h.average_entry_price} kind="money" /></td>
                  {/* An em dash when nothing was captured — never the entry
                      price, which would read as a flat position. */}
                  <td className="r"><Figure value={h.last_price} kind="money" /></td>
                  {stops && <td className="r"><Figure value={h.stop_price} kind="money" /></td>}
                  <td className="r"><Figure value={h.unrealised} kind="money" /></td>
                  {stops && <td className="r"><Figure value={h.open_risk} kind="money" /></td>}
                  <td className="r">{h.sessions_held ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroller>
      </div>
      <ul className="paper__narrow" aria-label="Holdings">
        {holdings.map((h) => {
          const cost = h.average_entry_price * h.quantity;
          const pct = h.unrealised !== null && cost > 0 ? h.unrealised / cost : null;
          return (
            <li key={h.instrument_id} className="paper__holding">
              <div className="paper__holding-line">
                <span className="paper__name">
                  {h.reference}{" "}
                  <span className="paper__dim">
                    {formatFigure(h.quantity, "quantity")} sh{h.side === "short" ? " short" : ""}
                  </span>
                </span>
                <span className="num">
                  <Figure value={h.unrealised} kind="money" />
                  {pct !== null && <span className="paper__dim"> ({signed(pct)})</span>}
                </span>
              </div>
              <div className="paper__dim">
                last {formatFigure(h.last_price, "money")},{" "}
                {stops &&
                  `stop ${formatFigure(h.stop_price, "money")}, at risk ${formatFigure(h.open_risk, "money")}, `}
                held {h.sessions_held ?? "—"} days
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/**
 * Refusals grouped by why, in words, with the names under each reason.
 *
 * The same engine sentence eleven times read as noise and hid the one refusal
 * that was different. The engine's own text is kept, one click away.
 */
function RefusalGroups({ refusals, dated }: { refusals: PaperRefusal[]; dated?: boolean }) {
  const groups = new Map<string, PaperRefusal[]>();
  for (const r of refusals) {
    const key = reasonsText(r.reasons);
    groups.set(key, [...(groups.get(key) ?? []), r]);
  }
  const ordered = [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
  return (
    <div className="paper__groups">
      {ordered.map(([why, rows]) => (
        <div className="paper__group" key={why}>
          <div className="paper__group-head">
            <span className="paper__group-why">{why}</span>
            <span className="paper__dim">{rows.length}</span>
          </div>
          <div className="paper__group-names">
            {rows
              .map((r) => (dated ? `${r.reference} (${r.session})` : r.reference))
              .join(", ")}
          </div>
          {rows.some((r) => r.detail) && (
            <details className="paper__group-detail">
              <summary>The engine's words</summary>
              <ul>
                {rows.map((r, i) => (
                  <li key={`${r.session}-${r.instrument_id ?? i}-${i}`}>
                    {r.reference}, {r.session}, {r.stage ?? "unknown stage"}
                    {r.detail ? `: ${r.detail}` : ""}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ))}
    </div>
  );
}

/**
 * Each closed trade with its exit and what it made, and a line totalling them.
 *
 * A result comes only from the fills the run wrote. `positions.realised_pnl`
 * is 0 on every close, so a book written before fills were recorded shows a
 * dash and says why, rather than a page of trades that each broke even.
 */
function ClosedTrades({ book }: { book: PaperBook }) {
  const closed = book.closed ?? [];
  const summary = book.closed_summary;
  return (
    <>
      {!book.results_recorded ? (
        <p className="paper__dim">
          Results not recorded: this book was written before the nightly run
          began recording fills (28 November 2026), so no exit price exists for
          these trades.
        </p>
      ) : (
        summary &&
        summary.with_result > 0 && (
          <p className="paper__summary">
            {summary.with_result} with a result, {summary.won} made money,{" "}
            {summary.net_pnl !== null ? (
              <>
                net <Figure value={summary.net_pnl} kind="money" /> after commissions
              </>
            ) : (
              <>
                <Figure value={summary.gross_pnl} kind="money" /> before commissions
              </>
            )}
          </p>
        )
      )}
      <TableScroller>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Held</th>
              <th className="r">Entry</th>
              <th className="r">Exit</th>
              <th className="r">Result</th>
              <th className="r">Return</th>
            </tr>
          </thead>
          <tbody>
            {closed.map((c) => (
              <tr key={`${c.instrument_id}-${c.opened_on}`}>
                <td className="paper__name">{c.reference}</td>
                <td className="paper__dim">
                  {c.opened_on} → {c.closed_on ?? "—"}
                  {c.sessions_held !== null ? `, ${c.sessions_held} days` : ""}
                </td>
                <td className="r"><Figure value={c.average_entry_price} kind="money" /></td>
                <td className="r"><Figure value={c.exit_price} kind="money" /></td>
                <td className="r">
                  <Figure value={c.net_pnl ?? c.gross_pnl} kind="money" />
                </td>
                <td className="r">{c.return_pct === null ? "—" : signed(c.return_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroller>
    </>
  );
}

/** A short is opened by a sale and closed by a purchase, so the order's side is
 * said in words rather than as "buy"/"sell", which would read a short sale as
 * a sale of something held (docs/SHORT_SIDE_DESIGN.md §5). */
const SIDE_WORDS: Record<string, string> = {
  buy: "buy",
  sell: "sell",
  sell_short: "sell short",
  buy_to_cover: "buy to cover",
};

function OrderRow({
  order,
  stops,
  upcoming,
}: {
  order: PaperOrder;
  stops: boolean;
  upcoming?: boolean;
}) {
  const tone =
    order.status === "filled" ? "good" : order.status === "new" ? "accent" : "neutral";
  const words = SIDE_WORDS[order.side] ?? order.side.replace(/_/g, " ");
  const side = upcoming ? `will ${words}` : words;
  const opening = order.side === "buy" || order.side === "sell_short";
  return (
    <div className="paper__row">
      <Pill tone={opening ? "accent" : "warning"}>{side}</Pill>
      <span className="paper__name">{order.reference}</span>
      <span className="paper__dim">
        {formatFigure(order.quantity, "quantity")} shares, decided {order.decided_on ?? "—"}
        {stops && order.intended_stop_price !== null &&
          `, stop ${formatFigure(order.intended_stop_price, "money")}`}
      </span>
      {!upcoming && <Pill tone={tone}>{order.status}</Pill>}
    </div>
  );
}

/**
 * The book against holding every stock it could have picked, both from 1.0 at
 * the first recorded close. Labelled at the line ends rather than by a legend,
 * and the benchmark is a dashed grey reference so it never reads as a second
 * portfolio.
 *
 * **Axes, because a line with none cannot be read for size.** The review
 * found a 48px sparkline: it showed that the book moved, not by how much or
 * over what dates. The y-axis is change since the first close, which is the
 * question asked of it; the x-axis names the first, middle and last
 * sessions. The worst peak-to-trough fall of the book is shaded and named,
 * because the risk a reader has to sit through is the part a final return
 * hides. Text sits outside the SVG: the drawing stretches to its box and
 * would distort any letters inside it.
 */
const TOP = 2;
const PLOT = 44;

function EquityChart({
  points,
  benchmark,
}: {
  points: { session: string; equity: number }[];
  benchmark: PaperBenchmark | undefined;
}) {
  const base = points[0]!.equity || 1;
  const book = points.map((p) => p.equity / base);
  const bySession = new Map(
    (benchmark?.available ? (benchmark.history ?? []) : []).map((h) => [h.session, h.level]),
  );
  const held = points.map((p) => bySession.get(p.session) ?? null);
  const shown = [1, ...book, ...held.filter((v): v is number => v !== null)];
  const lo = Math.min(...shown);
  const hi = Math.max(...shown);
  const span = hi - lo || 1;
  const n = points.length - 1;
  const xAt = (i: number) => (i / n) * 100;
  const yAt = (v: number) => TOP + PLOT - ((v - lo) / span) * PLOT;
  const path = (values: (number | null)[]) =>
    values
      .map((v, i) => {
        if (v === null) return "";
        return `${i === 0 || values[i - 1] === null ? "M" : "L"}${xAt(i).toFixed(2)},${yAt(v).toFixed(2)}`;
      })
      .join(" ");
  const first = points[0]!.session;
  const last = points.at(-1)!.session;
  const middle = points[Math.floor(n / 2)]!.session;
  const bookReturn = book.at(-1)! - 1;
  const heldReturn = held.at(-1);
  const fall = worstFall(book);
  // Ticks at the top, the start and the bottom; the start line is drawn only
  // when it is not already an edge, and a tick too close to it is dropped.
  const ticks = [...new Set([hi, lo])].filter(
    (v) => v === 1 || Math.abs(yAt(v) - yAt(1)) > 6,
  );
  if (lo < 1 && hi > 1) ticks.push(1);
  const pct = (y: number) => `${(y / (TOP * 2 + PLOT)) * 100}%`;
  return (
    <Card title={`Since ${first}`}>
      <div className="paper__chart">
        <div className="paper__yaxis" aria-hidden="true">
          {ticks.map((v) => (
            <span key={v} style={{ top: pct(yAt(v)) }}>
              {v === 1 ? "0%" : signed(v - 1)}
            </span>
          ))}
        </div>
        <svg
          className="paper__spark"
          viewBox={`0 0 100 ${TOP * 2 + PLOT}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`From ${first} to ${last}: the book ${signed(bookReturn)}${
            heldReturn !== null && heldReturn !== undefined
              ? `, holding every stock ${signed(heldReturn - 1)}`
              : ""
          }${
            fall
              ? `; its worst fall ${signed(fall.fall)}, ${points[fall.from]!.session} to ${points[fall.to]!.session}`
              : ""
          }`}
        >
          {fall && (
            <rect
              className="paper__spark-fall"
              x={xAt(fall.from)}
              width={Math.max(xAt(fall.to) - xAt(fall.from), 0.5)}
              y={0}
              height={TOP * 2 + PLOT}
            />
          )}
          {ticks.map((v) => (
            <line
              key={v}
              className={v === 1 ? "paper__spark-start" : "paper__spark-grid"}
              x1={0}
              x2={100}
              y1={yAt(v)}
              y2={yAt(v)}
              vectorEffect="non-scaling-stroke"
            />
          ))}
          {heldReturn !== null && heldReturn !== undefined && (
            <path className="paper__spark-held" d={path(held)} vectorEffect="non-scaling-stroke" />
          )}
          <path className="paper__spark-book" d={path(book)} vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="paper__xaxis" aria-hidden="true">
          <span>{first}</span>
          {n >= 4 && <span>{middle}</span>}
          <span>{last}</span>
        </div>
      </div>
      <div className="paper__legend">
        <span>
          <span className="paper__key paper__key--book" /> The book {signed(bookReturn)}
        </span>
        {heldReturn !== null && heldReturn !== undefined ? (
          <span>
            <span className="paper__key paper__key--held" /> Holding every stock{" "}
            {signed(heldReturn - 1)}
          </span>
        ) : (
          <span className="paper__dim">No comparison: {benchmark?.note ?? "not computed"}</span>
        )}
        {fall ? (
          <span>
            <span className="paper__key paper__key--fall" /> Worst fall {signed(fall.fall)},{" "}
            {points[fall.from]!.session} to {points[fall.to]!.session}
          </span>
        ) : (
          <span className="paper__dim">Never below a previous high</span>
        )}
      </div>
    </Card>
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
      {count === 0 ? <p className="paper__dim">{empty}</p> : children}
    </Card>
  );
}
