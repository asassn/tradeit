import { useOutletContext } from "react-router-dom";
import { Caution, Provenance, Unresolved } from "@/components/Absence";
import { Figure } from "@/components/Figure";
import { Card, Finding, PageHeader, Spinner, Stat, StatRow, TableScroller } from "@/components/Primitives";
import { ApiError, getForwardHealth, type ForwardHealth, type Health } from "@/lib/api";
import { plainDay, sessionDay } from "@/lib/dates";
import { useAsync } from "@/lib/useAsync";
import "./CaptureHealthView.css";

/**
 * **Whether the prices are up to date, answered first.**
 *
 * A scheduled job does not crash; it stops, and the record simply ceases to
 * grow. A screen of healthy-looking totals while the nightly run has been dead
 * a week is worse than no screen, so the finding is the last session captured
 * and what is missing, and every total is below it.
 *
 * "Data and capture" until 2026-12-15, opening on database names and counting
 * "symbol-sessions observed" and "silent symbol-sessions". Those are the same
 * figures here, in words.
 */
const header = (
  <PageHeader
    title="Data health"
    subtitle="Whether the nightly price run is working, and which files this dashboard is reading."
  />
);

export function CaptureHealthView() {
  const { data, error, loading } = useAsync(getForwardHealth, []);
  const health = useOutletContext<Health | null>();

  if (loading) return <Spinner label="Checking the nightly price run" />;
  return (
    <>
      {header}
      {error ? (
        <Unresolved
          what="Price freshness"
          reason={
            error instanceof ApiError && error.status === 501
              ? "The nightly prices are in a file of their own, and it is not attached. Start the dashboard with --forward and the path to it."
              : error.message
          }
        />
      ) : !data || data.asks === 0 ? (
        <Unresolved
          what="Price freshness"
          reason={data?.note ?? "The nightly price run has recorded nothing yet."}
        />
      ) : (
        <Capture data={data} />
      )}
      <Sources health={health} />
    </>
  );
}

function Capture({ data }: { data: ForwardHealth }) {
  const missed = data.missed_count ?? 0;
  const names = data.missed_sessions ?? [];
  const age = data.age_days ?? 0;
  const ran = age < 1 ? `${Math.max(1, Math.round(age * 24))} hours ago` : `${age.toFixed(1)} days ago`;
  const last = data.last_session ? sessionDay(data.last_session) : "an unknown date";
  // **Behind means a session was missed, on the exchange calendar.** A
  // four-day age rule alone read as working on 2026-11-28 while Friday the
  // 27th had never been asked for. The age rule still catches a record
  // nobody can date against the calendar.
  const stopped = missed === 0 && data.stale === true;

  return (
    <>
      <Finding
        says={
          missed > 0
            ? `Prices are behind: ${missed} trading day${missed === 1 ? " is" : "s are"} missing since ${last}.`
            : stopped
              ? `The nightly price run appears to have stopped. It last recorded ${last}.`
              : `Prices are up to date, to the close of ${last}.`
        }
      >
        <p>The nightly run last asked for prices {ran}.</p>
      </Finding>

      {missed > 0 && (
        <Caution
          title={names.length > 0 ? `Missing: ${names.map((d) => plainDay(d)).join(", ")}` : "Missing days"}
        >
          The run starts at 22:10, and a Mac asleep at that time misses it. The next run asks for
          the missing days again, so nothing is lost if it happens soon. The practice portfolio
          makes no decisions until it does.
        </Caution>
      )}
      {stopped && (
        <Caution title="Nothing asked for recently">
          More than {data.stale_after_days} days have passed since the last request.
        </Caution>
      )}

      <StatRow>
        <Stat
          label="Stocks followed"
          value={<Figure value={data.symbols} kind="count" />}
          context={`over ${data.sessions} trading days`}
        />
        <Stat
          label="Price checks recorded"
          value={<Figure value={data.interpretable_asks} kind="count" />}
          context="one stock on one day"
        />
        <Stat
          label="Checks with no price"
          value={<Figure value={data.silent_observations} kind="count" />}
          context="kept on purpose: a stock that stops trading shows up here first"
        />
      </StatRow>

      {!!data.recent_sessions?.length && (
        <Card title="Recent trading days" flush>
          <TableScroller>
            <table>
              <thead>
                <tr>
                  <th>Trading day</th>
                  <th className="r">Price checks</th>
                  <th className="r">With no price</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_sessions.map((s) => (
                  <tr key={s.session_date}>
                    <td className="num">{sessionDay(s.session_date)}</td>
                    <td className="r">
                      <Figure value={s.asks} kind="count" />
                    </td>
                    <td className="r">
                      <Figure value={s.silent} kind="count" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroller>
        </Card>
      )}

      <Provenance
        summary="How these are counted"
        lines={[
          "A day checked by more than one run counts each time, so some days show two or three times the usual number.",
          ...(data.silent_note ? [data.silent_note] : []),
          ...(data.earlier_asks && data.earlier_note
            ? [`${data.earlier_asks} ${data.earlier_note}`]
            : []),
        ]}
      />
    </>
  );
}

/**
 * Which files this dashboard is reading, each with what it is for. Reading one
 * while meaning another is this project's commonest confusion: until
 * 2026-12-15 the preview served a backtest file from October that had since
 * been corrected, and only this list could have said so.
 */
function Sources({ health }: { health: Health | null }) {
  if (!health) return null;
  const file = (url: string) => url.split(/[/\\]/).pop() ?? url;
  const on = (attached: boolean | undefined) => (attached ? "Attached" : "Not attached");
  const rows: { name: string; use: string; value: string; title?: string }[] = [
    {
      name: "Backtest decisions",
      use: "Past decisions, and the whole-period backtest",
      value: file(health.record),
      title: health.record,
    },
    {
      name: "Yearly tests",
      use: "Backtests, year by year",
      value: health.walkforward ? file(health.walkforward) : "Read from the file above",
      ...(health.walkforward ? { title: health.walkforward } : {}),
    },
    {
      name: "Research data",
      use: "Company names, filings and price history",
      value: on(health.corpus_attached),
    },
    { name: "Nightly prices", use: "The latest closes", value: on(health.forward_attached) },
    {
      name: "Practice portfolio",
      use: "Today, Opportunities and Ask",
      value: on(health.paper_attached),
    },
  ];
  return (
    <Card title="What this dashboard is reading">
      <dl className="sources">
        {rows.map((r) => (
          <div key={r.name} className="sources__row">
            <dt>
              {r.name}
              <span className="sources__use">{r.use}</span>
            </dt>
            <dd title={r.title}>{r.value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
