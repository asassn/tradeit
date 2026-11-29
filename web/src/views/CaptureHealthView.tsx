import { Caution, Unresolved } from "@/components/Absence";
import { Figure } from "@/components/Figure";
import {
  Card,
  Empty,
  PageHeader,
  Spinner,
  Stat,
  StatRow,
  TableScroller,
} from "@/components/Primitives";
import { useOutletContext } from "react-router-dom";
import { ApiError, getForwardHealth, type Health } from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import "./CaptureHealthView.css";

/**
 * The nightly capture agent — the only live-updating data in the system.
 *
 * **Liveness leads, and the totals follow.** A scheduled job does not crash;
 * it stops, and the record simply ceases to grow. A screen showing 5,176
 * observations and a healthy tick while the agent has been dead a week is
 * worse than no screen, so the age of the most recent ask is the headline and
 * everything else is context.
 */
export function CaptureHealthView() {
  const { data, error, loading } = useAsync(getForwardHealth, []);
  const health = useOutletContext<Health | null>();

  if (loading) return <Spinner />;
  if (error) {
    return (
      <Unresolved
        what="Capture health"
        reason={
          error instanceof ApiError && error.status === 501
            ? "The nightly capture writes a different database from the decision record. Start the dashboard with --forward to enable this view."
            : error.message
        }
      />
    );
  }
  if (!data) return <Empty>Nothing to show.</Empty>;
  if (data.asks === 0) {
    return (
      <>
        <PageHeader title="Capture health" />
        <Unresolved what="Capture" reason={data.note ?? "No capture has run."} />
      </>
    );
  }

  const age = data.age_days ?? 0;
  const missed = data.missed_count ?? 0;
  // **Behind means a session was missed, on the exchange calendar.** The
  // four-day age rule alone read "within the window, the agent working" on
  // 2026-11-28 while Friday 27 November had never been asked for. The age
  // rule still catches a record nobody can date against the calendar.
  const stale = missed > 0 || data.stale === true;

  return (
    <>
      <PageHeader
        title="Data and capture"
        subtitle="What this dashboard is reading, and the unattended nightly agent that keeps the prices current"
      />

      <Sources health={health} />

      <Card>
        <div className="hero">
          <div>
            <div className="hero__cap">Sessions missed</div>
            <div
              className="hero__big num"
              style={stale ? { color: "var(--critical-ink)" } : undefined}
            >
              {missed === 0 ? "None" : missed}
            </div>
            <p className="hero__ctx">
              Last session captured: {data.last_session ?? "—"}. Most recent ask{" "}
              {age < 1 ? `${Math.round(age * 24)} hours` : `${age.toFixed(1)} days`} ago.
            </p>
          </div>
          <div>
            {/* Status never rests on colour alone: the verdict is a sentence
                as well, because a red number read at a glance by somebody who
                does not know the threshold means nothing. */}
            {missed > 0 ? (
              <Caution
                title={
                  data.missed_sessions && data.missed_sessions.length > 0
                    ? `Not captured: ${data.missed_sessions.join(", ")}`
                    : `${missed} sessions not captured`
                }
              >
                Trading sessions have closed since {data.last_session} and the
                nightly capture has not asked about them. It asks at 22:10 and a
                Mac asleep then misses the run; the next run that happens asks
                for the missed sessions again, so nothing is lost if it runs
                soon. The paper book does not advance until it does.
              </Caution>
            ) : stale ? (
              <Caution title="The agent appears to have stopped">
                Nothing has been asked for longer than {data.stale_after_days} days.
              </Caution>
            ) : (
              <p className="hero__ctx">
                Up to date: every session that has closed has been asked
                about. Weekends and market holidays are not counted.
              </p>
            )}
          </div>
        </div>
      </Card>

      <StatRow>
        <Stat
          label="Symbol-sessions observed"
          value={<Figure value={data.interpretable_asks} kind="count" />}
          context="The evidence count — asks whose rows_returned describes the session"
        />
        <Stat
          label="Symbols"
          value={<Figure value={data.symbols} kind="count" />}
          context={`across ${data.sessions} sessions`}
        />
        <Stat
          label="Silent symbol-sessions"
          value={<Figure value={data.silent_observations} kind="count" />}
          context="Evidence, not failures — what a delisting is made of"
        />
        <Stat
          label="Earlier asks"
          value={<Figure value={data.earlier_asks} kind="count" />}
          context="Counted the fetch window, not the session — not comparable"
        />
      </StatRow>

      <Card title="Recent sessions" flush>
        {!data.recent_sessions?.length ? (
          <Empty>No sessions recorded.</Empty>
        ) : (
          <TableScroller>
            <table>
              <thead>
                <tr>
                  <th>Session</th>
                  <th className="r">Asks</th>
                  <th className="r">Silent</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_sessions.map((s) => (
                  <tr key={s.session_date}>
                    <td className="mono">{s.session_date}</td>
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
        )}
      </Card>

      <p className="foot" style={{ color: "var(--ink-3)", font: "var(--t-caption)" }}>
        {data.silent_note} {data.earlier_note}
      </p>
    </>
  );
}

/**
 * Which databases this dashboard is reading. It used to sit in the header of
 * every screen; it lives here now, where somebody checking looks for it.
 * Reading one database while meaning another is this project's commonest
 * confusion, so it is stated in full rather than summarised.
 */
function Sources({ health }: { health: Health | null }) {
  if (!health) return null;
  const record = health.record.replace(/^sqlite:\/+/, "/");
  const rows: [string, string][] = [
    ["Decision record", record],
    ["Research corpus", health.corpus_attached ? "attached" : "not attached"],
    ["Nightly price capture", health.forward_attached ? "attached" : "not attached"],
    ["Paper book", health.paper_attached ? "attached" : "not attached"],
  ];
  return (
    <Card title="What this dashboard is reading">
      <dl className="sources">
        {rows.map(([name, value]) => (
          <div key={name} className="sources__row">
            <dt>{name}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
