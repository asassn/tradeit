import { Link } from "react-router-dom";
import { Caution, Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import {
  getStrategies,
  type Strategy,
  type StrategyBook,
  type StrategyVersion,
  type TrialCost,
} from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import "./StrategiesView.css";

/**
 * Strategies: each one, what it does, where it stands, and the evidence.
 *
 * The stage on the ladder is the one the record holds -- promotions are
 * recorded with a citation and replayed through the lifecycle's rules -- so a
 * strategy the paper book runs stands no higher than its record, here
 * Validated, which says nothing about returns.
 * The first gate is checked each time the page opens and shown failing when
 * it fails. What the builder cannot do yet is listed, not hidden.
 *
 * The builder's first slice (STRATEGY_BUILDER.md §11): every stored version is
 * listed under its strategy, each can be drafted from or compared, and each
 * strategy says what testing a version would cost against the trial ledger.
 * Nothing on this screen can run a test, so nothing here spends a trial.
 */
export function StrategiesView() {
  const { data, error, loading } = useAsync(() => getStrategies(), []);
  if (loading) return <Spinner />;
  if (error) {
    return (
      <>
        <PageHeader title="Strategies" />
        <Unresolved what="Strategies" reason={error.message} />
      </>
    );
  }
  if (!data) return null;

  const byMandate = new Map(data.strategies.map((s) => [s.mandate, s]));
  return (
    <>
      <PageHeader
        title="Strategies"
        subtitle="Each strategy: what it does, where it stands on the way to real money, and the evidence."
      />

      <div className="strat__horizons" aria-label="By horizon">
        {(["day", "swing", "retirement"] as const).map((mandate) => {
          const s = byMandate.get(mandate);
          return (
            <div className={`strat__horizon${s ? " strat__horizon--on" : ""}`} key={mandate}>
              <div className="strat__label">{mandate}</div>
              {s ? (
                <a href={`#strategy-${s.name}`}>{s.title}</a>
              ) : (
                <div className="strat__dim">{data.unserved[mandate] ?? "No strategy."}</div>
              )}
            </div>
          );
        })}
      </div>

      {data.store.problems.length > 0 && (
        <Caution title={`${data.store.problems.length} strategy file${data.store.problems.length === 1 ? "" : "s"} could not be read`}>
          <ul className="strat__plain">
            {data.store.problems.map((p) => (
              <li key={p.file}>
                <code>{p.file}</code>: {p.reason}.
              </li>
            ))}
          </ul>
        </Caution>
      )}

      <div className="strat__list">
        {data.strategies.map((s) => (
          <StrategyCard
            key={s.name}
            strategy={s}
            versions={data.versions[s.name] ?? []}
            cost={data.trial_cost}
          />
        ))}
        <Card title="Not built yet">
          <ul className="strat__plain">
            {data.not_built.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}

function StrategyCard({
  strategy: s,
  versions,
  cost,
}: {
  strategy: Strategy;
  versions: StrategyVersion[];
  cost: TrialCost;
}) {
  return (
    <section className="strat__card" id={`strategy-${s.name}`} aria-label={s.title}>
      <header className="strat__head">
        <h2 className="strat__title">{s.title}</h2>
        <Pill tone="neutral">{s.mandate}</Pill>
        <span className="strat__dim" title={s.digest}>
          version {s.version} · {s.digest.slice(0, 8)}
        </span>
      </header>
      <p className="strat__summary">{s.summary}</p>
      <p className="strat__dim">{s.purpose}</p>
      {s.revision && (
        <p className="strat__dim" title={s.parent_digest ?? undefined}>
          {s.revision}
          {s.parent_digest && <> Replaced version {s.version - 1} ({s.parent_digest.slice(0, 8)}).</>}
        </p>
      )}

      <h3 className="strat__sub">Where it stands</h3>
      <ol className="strat__ladder" aria-label="Stages on the way to real money">
        {s.ladder.map((rung) => (
          <li
            key={rung.state}
            className={`strat__rung${rung.reached ? " is-reached" : ""}${rung.current ? " is-current" : ""}`}
            aria-current={rung.current ? "step" : undefined}
            title={rung.needs}
          >
            {rung.label}
          </li>
        ))}
      </ol>
      <p>
        <strong>{s.state_label}.</strong> {s.standing}
      </p>
      {s.next && (
        <p className="strat__dim">
          Next, {s.next.label.toLowerCase()}: {s.next.needs}
        </p>
      )}

      <h3 className="strat__sub">The first gate, checked now</h3>
      {s.first_gate.passes ? (
        <p>Passes: everything it refers to exists, and its timeframes suit its horizon.</p>
      ) : (
        <>
          <p className="strat__fail">
            Fails, with {s.first_gate.findings.length} finding
            {s.first_gate.findings.length === 1 ? "" : "s"}:
          </p>
          <ul className="strat__plain">
            {s.first_gate.findings.map((f) => (
              <li key={`${f.defect}:${f.subject}`}>
                {DEFECTS[f.defect] ?? f.defect.replace(/_/g, " ")}{" "}
                <details className="strat__raw">
                  <summary>As the check states it</summary>
                  <code>{f.subject}</code>: {f.detail}
                </details>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3 className="strat__sub">Evidence</h3>
      <ul className="strat__evidence">
        {s.findings.map((f) => (
          <li key={`${f.source}:${f.text}`}>
            <p>{f.text}</p>
            {f.caveat && <p className="strat__caveat">{f.caveat}</p>}
            <p className="strat__dim">
              {f.source}, {f.recorded}
            </p>
          </li>
        ))}
      </ul>
      {s.history.length > 0 && (
        <ul className="strat__plain">
          {s.history.map((h) => (
            <li key={h.recorded_at}>
              {h.from} → {h.to}: {h.citation}
            </li>
          ))}
        </ul>
      )}

      <h3 className="strat__sub">Versions</h3>
      {versions.length === 0 ? (
        <p className="strat__dim">No version of it is in the definition store.</p>
      ) : (
        <ol className="strat__versions" reversed>
          {[...versions].reverse().map((v) => (
            <VersionRow key={v.digest} version={v} current={s.digest} versions={versions} />
          ))}
        </ol>
      )}

      <h3 className="strat__sub">Testing it</h3>
      <TestingCost cost={cost} />

      <h3 className="strat__sub">Where it runs</h3>
      <ul className="strat__plain">
        {s.runs_in.length === 0 && <li>Nowhere: no paper book runs it.</li>}
        {s.runs_in.map((b) => (
          <li key={b.name}>{describeBook(b)}</li>
        ))}
      </ul>

      <details className="strat__params">
        <summary>The definition</summary>
        <dl>
          {s.parameters.map((p) => (
            <div key={p.label}>
              <dt>{p.label}</dt>
              <dd>{p.value}</dd>
            </div>
          ))}
          <div>
            <dt>Fingerprint</dt>
            <dd>
              <code>{s.digest}</code>
            </dd>
          </div>
        </dl>
      </details>
    </section>
  );
}

/**
 * One stored version: its stage, whether it runs, its note, and the two
 * things the builder can do with it. A version is compared with the one the
 * nightly run uses, or, for that one, with its parent.
 */
function VersionRow({
  version: v,
  current,
  versions,
}: {
  version: StrategyVersion;
  current: string;
  versions: StrategyVersion[];
}) {
  const against = v.digest === current ? v.parent_digest : current;
  const other = versions.find((o) => o.digest === against);
  return (
    <li className="strat__version">
      <div className="strat__version-head">
        <strong>Version {v.version}</strong>
        <span className="strat__dim" title={v.digest}>
          {v.digest.slice(0, 8)}
        </span>
        <Pill tone="neutral">{v.state_label}</Pill>
        {v.runs && <Pill tone="good">the nightly run uses this one</Pill>}
        {!v.first_gate.passes && <Pill tone="warning">fails the first gate</Pill>}
      </div>
      <p className="strat__dim">{v.summary}</p>
      {v.note && <p className="strat__dim">{v.note}</p>}
      <div className="strat__actions">
        <Link to={`/strategies/new?from=${v.digest}`}>New draft from this</Link>
        {other && (
          <Link to={`/strategies/compare?a=${v.digest}&b=${other.digest}`}>
            Compare with version {other.version}
          </Link>
        )}
      </div>
    </li>
  );
}

/** What testing any version would cost, read from the trial ledger file. */
export function TestingCost({ cost }: { cost: TrialCost }) {
  if (!cost.available) {
    return <p className="strat__dim">The cost of a test is not known: {cost.note}.</p>;
  }
  return (
    <p>
      Testing a version would be <strong>trial {cost.next_trial}</strong>. To count, its result
      must clear |t| &gt; {cost.hurdle_next.toFixed(4)}, and that raises the bar for every later
      test. Testing from this screen is not built yet; when it is, a test must name new
      information before it runs, because the search on these prices is closed (ADR-0040).
    </p>
  );
}

/** The first gate's defect codes in words. An unknown code shows as itself. */
const DEFECTS: Record<string, string> = {
  unknown_pattern: "Refers to a chart pattern the system has no name for.",
  unproducible_pattern: "Refers to a chart pattern nothing in the system can detect, so it would never fire.",
  unknown_timeframe: "Uses a bar size the system does not understand.",
  timeframe_outside_mandate: "Turns on a timeframe its horizon does not allow.",
  base_coarser_than_target: "Builds bars from data coarser than the bars it needs.",
  nothing_enabled: "Has no timeframe turned on, so it can never trade.",
  pattern_timeframe_mismatch: "Looks for a pattern at timeframes it does not decide on.",
};

function describeBook(b: StrategyBook): string {
  if (!b.attached) return `Paper book ${b.name}: not attached to this dashboard.`;
  if (b.found === false) return `Paper book ${b.name}: not in the attached paper record.`;
  if (!b.sessions_recorded) {
    return `Paper book ${b.name}: set up to decide from ${b.inception_date}; no session recorded yet.`;
  }
  const worth =
    b.equity !== null && b.equity !== undefined
      ? `, worth ${formatFigure(b.equity, "money")} from ${formatFigure(b.initial_capital, "money")}`
      : "";
  return `Paper book ${b.name}: ${b.sessions_recorded} session${b.sessions_recorded === 1 ? "" : "s"} recorded, ${b.first_session} to ${b.last_session}${worth}.`;
}
