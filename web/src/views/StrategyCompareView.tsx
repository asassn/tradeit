import { Link, useSearchParams } from "react-router-dom";
import { Unresolved } from "@/components/Absence";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import { getComparison, type ComparedVersion } from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import "./StrategiesView.css";

/**
 * Two versions side by side (STRATEGY_BUILDER.md §6 and §11.1). The fields
 * that differ are marked; each version's stage, gate and recorded findings sit
 * under it. **No score, no ranking, no "better"**: results would sit side by
 * side only from registered trials over one window, and the screen says so
 * rather than lining up findings measured on different windows.
 */
export function StrategyCompareView() {
  const [params] = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const { data, error, loading } = useAsync(() => getComparison(a, b), [a, b]);
  if (loading) return <Spinner />;
  const header = <PageHeader title="Compare versions" />;
  if (error) {
    return (
      <>
        {header}
        <Unresolved what="The comparison" reason={error.message} />
      </>
    );
  }
  if (!data) return null;
  if (!data.available) {
    return (
      <>
        {header}
        <Unresolved what="The comparison" reason={`${data.note[0]!.toUpperCase()}${data.note.slice(1)}.`} />
      </>
    );
  }
  const { a: left, b: right, differs } = data;
  return (
    <>
      <PageHeader
        title={`Version ${left.version} against version ${right.version}`}
        subtitle={`Side by side, not ranked. ${differs.length === 0 ? "No field differs." : `${differs.length} field${differs.length === 1 ? "" : "s"} differ${differs.length === 1 ? "s" : ""}.`}`}
      />
      <div className="strat__list">
        <Card title="The definitions">
          <div className="cmp__rows">
            {left.fields.map((f, i) => {
              const other = right.fields[i]!;
              const diff = differs.includes(f.key);
              return (
                <div key={f.key} className={`cmp__row${diff ? " is-diff" : ""}`}>
                  <div className="cmp__label">
                    {f.label}
                    {diff && <span className="cmp__flag">differs</span>}
                  </div>
                  <div className="cmp__value">
                    <span className="strat__dim">v{left.version}</span> {f.value}
                  </div>
                  <div className="cmp__value">
                    <span className="strat__dim">v{right.version}</span> {other.value}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
        <div className="cmp__sides">
          <Side v={left} />
          <Side v={right} />
        </div>
        <Card title="Results">
          <p>{data.results_note}</p>
        </Card>
        <p>
          <Link to="/strategies">Back to Strategies</Link>
        </p>
      </div>
    </>
  );
}

function Side({ v }: { v: ComparedVersion }) {
  return (
    <section className="strat__card" aria-label={`Version ${v.version}`}>
      <header className="strat__head">
        <h2 className="strat__title">Version {v.version}</h2>
        <Pill tone="neutral">{v.state_label}</Pill>
        {v.runs && <Pill tone="good">the nightly run uses this one</Pill>}
      </header>
      <p className="strat__dim" title={v.digest}>
        {v.digest.slice(0, 8)} · {v.author}
        {v.parent_digest ? ` · from ${v.parent_digest.slice(0, 8)}` : ""}
      </p>
      {v.note && <p>{v.note}</p>}
      <p className={v.first_gate.passes ? "" : "strat__fail"}>
        First gate: {v.first_gate.passes ? "passes." : `fails (${v.first_gate.findings}).`}
      </p>
      <h3 className="strat__sub">Recorded findings</h3>
      {v.findings.length === 0 ? (
        <p className="strat__dim">None recorded for this version.</p>
      ) : (
        <ul className="strat__evidence">
          {v.findings.map((f) => (
            <li key={`${f.source}:${f.text}`}>
              <p>{f.text}</p>
              {f.caveat && <p className="strat__caveat">{f.caveat}</p>}
              <p className="strat__dim">
                {f.source}, {f.recorded}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Link to={`/strategies/new?from=${v.digest}`}>New draft from this</Link>
    </section>
  );
}
