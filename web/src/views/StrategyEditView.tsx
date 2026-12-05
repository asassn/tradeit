import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Unresolved } from "@/components/Absence";
import { Card, PageHeader, Pill, Spinner } from "@/components/Primitives";
import {
  checkDraft,
  getStrategies,
  saveDraft,
  type DraftCheck,
  type StrategiesPayload,
  type StrategyVersion,
} from "@/lib/api";
import { useAsync } from "@/lib/useAsync";
import { TestingCost } from "./StrategiesView";
import "./StrategiesView.css";

/**
 * The editor: a new version drafted from an existing one (STRATEGY_BUILDER.md
 * §11.1). It offers what a definition can be run with today -- the crossover's
 * two windows and the stop -- and nothing else; the engine settings and the
 * horizon are shown and not editable, and what the registries hold but cannot
 * run is listed rather than offered. The first gate is checked as you type.
 *
 * Saving writes a new file at Draft that names its parent and inherits none of
 * its evidence. It does not commit, and nothing here can run a test.
 */
export function StrategyEditView() {
  const [params] = useSearchParams();
  const from = params.get("from") ?? "";
  const { data, error, loading } = useAsync(() => getStrategies(), []);
  if (loading) return <Spinner />;
  if (error) {
    return (
      <>
        <PageHeader title="New draft" />
        <Unresolved what="The editor" reason={error.message} />
      </>
    );
  }
  if (!data) return null;
  const parent = Object.values(data.versions)
    .flat()
    .find((v) => v.digest === from);
  if (!parent) {
    return (
      <>
        <PageHeader title="New draft" />
        <Unresolved
          what="The editor"
          reason={`No version ${from ? from.slice(0, 8) : "was named"} is in the definition store. Start from a version on the Strategies screen.`}
        />
      </>
    );
  }
  return <Editor parent={parent} data={data} />;
}

/** "8" → "0.08", without floating-point noise for the ordinary cases. */
const fraction = (percent: string) => {
  const n = Number(percent);
  return Number.isFinite(n) ? String(Math.round(n * 1e6) / 1e8) : "";
};

function Editor({ parent, data }: { parent: StrategyVersion; data: StrategiesPayload }) {
  const [fast, setFast] = useState(String(parent.inputs.fast));
  const [slow, setSlow] = useState(String(parent.inputs.slow));
  const [stop, setStop] = useState(String(Number(parent.inputs.stop_pct) * 100));
  const [note, setNote] = useState("");
  const [check, setCheck] = useState<DraftCheck | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<{ created: boolean; version: StrategyVersion } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const draft = { parent: parent.digest, fast: Number(fast), slow: Number(slow), stop_pct: fraction(stop) };

  // The gate and the input check run on every change, a moment after typing stops.
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      checkDraft(draft)
        .then((c) => live && setCheck(c))
        .catch((e: Error) => live && setCheck({ ok: false, problems: [e.message] }));
    }, 250);
    return () => {
      live = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fast, slow, stop]);

  const writable = data.store.writable;
  const ready = check?.ok === true && check.existing === null && check.differs.length > 0;
  const canSave = writable && ready && note.trim() !== "" && !saving && !saved;

  const save = () => {
    setSaving(true);
    setFailure(null);
    saveDraft({ ...draft, note })
      .then(setSaved)
      .catch((e: Error) => setFailure(e.message))
      .finally(() => setSaving(false));
  };

  const was: Record<string, string> = {
    "Short average": `${parent.inputs.fast} days`,
    "Long average": `${parent.inputs.slow} days`,
    Stop: `${Number(parent.inputs.stop_pct) * 100}%`,
  };
  const now: Record<string, string> = {
    "Short average": `${fast} days`,
    "Long average": `${slow} days`,
    Stop: `${stop}%`,
  };
  const fixed = parent.fields.filter((f) => !["fast", "slow", "stop"].includes(f.key));

  return (
    <>
      <PageHeader
        title="New draft"
        subtitle={`From version ${parent.version} of ${parent.name.replace(/_/g, " ")}, which stands at ${parent.state_label}. The draft starts at Draft and inherits none of its evidence.`}
      />
      <div className="strat__list">
        <Card title="What it does">
          <form
            className="edit__form"
            onSubmit={(e) => {
              e.preventDefault();
              if (canSave) save();
            }}
          >
            <Field label="Short average, in days" was={was["Short average"]!}>
              <input inputMode="numeric" value={fast} onChange={(e) => setFast(e.target.value)} />
            </Field>
            <Field label="Long average, in days" was={was["Long average"]!}>
              <input inputMode="numeric" value={slow} onChange={(e) => setSlow(e.target.value)} />
            </Field>
            <Field label="Stop, % below the entry" was={was.Stop!}>
              <input inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)} />
            </Field>

            <Verdict check={check} parent={parent} was={was} now={now} />

            <label className="edit__field edit__field--wide">
              <span>What changed and why</span>
              <textarea
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="One or two sentences. Kept with the version, so whoever reads it later knows why it exists."
              />
            </label>

            {!writable && (
              <p className="strat__dim" role="note">
                Saving is off: the dashboard was started without <code>--strategies</code>, or
                is reachable from beyond this machine. You can still check a draft here.
              </p>
            )}
            {failure && (
              <p className="strat__fail" role="alert">
                Not saved: {failure}
              </p>
            )}
            {saved ? (
              <div className="edit__saved" role="status">
                <p>
                  <strong>
                    {saved.created
                      ? `Saved as version ${saved.version.version}`
                      : `Already saved as version ${saved.version.version}`}
                  </strong>{" "}
                  ({saved.version.digest.slice(0, 8)}). It stands at Draft. It is a file in{" "}
                  <code>strategies/</code>; nothing has been committed, and nothing has been
                  tested.
                </p>
                <div className="strat__actions">
                  <Link to={`/strategies/compare?a=${saved.version.digest}&b=${parent.digest}`}>
                    Compare with version {parent.version}
                  </Link>
                  <Link to="/strategies">Back to Strategies</Link>
                </div>
              </div>
            ) : (
              <button type="submit" className="edit__save" disabled={!canSave}>
                {saving ? "Saving…" : "Save as a new draft"}
              </button>
            )}
          </form>
        </Card>

        <Card title="Not changed here">
          <dl className="edit__fixed">
            {fixed.map((f) => (
              <div key={f.key}>
                <dt>{f.label}</dt>
                <dd>{f.value}</dd>
              </div>
            ))}
          </dl>
          <p className="strat__dim">
            The horizon and the engine settings — risk per trade, sizing, the stop ladder — are
            the parent's. They are portfolio controls, kept out of a strategy's reach.
          </p>
        </Card>

        <Card title="Not composable yet">
          <ul className="strat__plain">
            {data.not_composable.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </Card>

        <Card title="Testing it">
          <TestingCost cost={data.trial_cost} />
        </Card>
      </div>
    </>
  );
}

function Field({
  label,
  was,
  children,
}: {
  label: string;
  was: string;
  children: React.ReactNode;
}) {
  return (
    <label className="edit__field">
      <span>{label}</span>
      {children}
      <span className="strat__dim">was {was}</span>
    </label>
  );
}

/** What the draft would be: its problems, or what differs, the gate, and a twin. */
function Verdict({
  check,
  parent,
  was,
  now,
}: {
  check: DraftCheck | null;
  parent: StrategyVersion;
  was: Record<string, string>;
  now: Record<string, string>;
}) {
  if (check === null) return <p className="strat__dim edit__field--wide">Checking…</p>;
  if (!check.ok) {
    return (
      <ul className="strat__fail edit__field--wide" role="alert">
        {check.problems.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
    );
  }
  return (
    <div className="edit__verdict edit__field--wide" aria-live="polite">
      <p>{check.summary}</p>
      {check.existing ? (
        <p>
          <Pill tone="neutral">already exists</Pill> This is version {check.existing.version}
          {check.existing.digest === parent.digest ? ", the one you started from" : ""}: nothing
          new to save.
        </p>
      ) : (
        <ul className="strat__plain">
          {check.differs.map((label) => (
            <li key={label}>
              {label}: {was[label]} → {now[label]}
            </li>
          ))}
        </ul>
      )}
      <p className={check.first_gate.passes ? "" : "strat__fail"}>
        First gate:{" "}
        {check.first_gate.passes
          ? "passes — everything it refers to exists, and its timeframes suit its horizon."
          : `fails, with ${check.first_gate.findings.length} finding${check.first_gate.findings.length === 1 ? "" : "s"}.`}
      </p>
    </div>
  );
}
