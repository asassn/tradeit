import { Unresolved } from "@/components/Absence";
import { formatFigure } from "@/components/Figure";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import { getStrategies, type Strategy, type StrategyBook } from "@/lib/api";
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

      <div className="strat__list">
        {data.strategies.map((s) => (
          <StrategyCard key={s.name} strategy={s} />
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

function StrategyCard({ strategy: s }: { strategy: Strategy }) {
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
