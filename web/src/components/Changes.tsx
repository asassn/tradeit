import type { SessionChanges } from "@/lib/api";
import "./Changes.css";

/**
 * What changed at a close, grouped: value, trades, orders for the next open,
 * stops that moved, refusals, and the stocks the rule read differently.
 *
 * Shared by Today, which shows it without sources so the morning read stays
 * short, and Ask, which shows the row behind every line. Both render the same
 * payload (src/tradeit/api/changes_route.py), so the two cannot disagree.
 *
 * **A quiet close is said, not left blank.** When the session's decision is
 * recorded and nothing traded, was decided or was refused, one line says so;
 * when it is not recorded, the payload's `unknown` says that instead, and an
 * empty screen never stands for either.
 *
 * The rule group can run long on a day the market turns, so beyond `limit`
 * lines the rest sit one click away rather than pushing the holdings off the
 * first screen of a phone.
 */
export function ChangeGroups({
  changes,
  sources = false,
  limit,
  unknownTone = "flat",
}: {
  changes: SessionChanges;
  sources?: boolean;
  /** How many lines a group shows before the rest fold away. */
  limit?: number;
  unknownTone?: "flat" | "warning";
}) {
  const groups = (changes.groups ?? []).filter((g) => g.items.length > 0);
  const acted = groups.some((g) => ["filled", "decided", "refused"].includes(g.key));
  const unknown = changes.unknown ?? [];

  const line = (text: string, source: string, key: number) => (
    <li key={key}>
      <span>{text}</span>
      {sources && <span className="changes__source">From {source}</span>}
    </li>
  );

  return (
    <div className="changes">
      {groups.map((g) => {
        const shown = limit === undefined ? g.items : g.items.slice(0, limit);
        const rest = limit === undefined ? [] : g.items.slice(limit);
        return (
          <section className="changes__group" key={g.key} aria-label={g.title}>
            <h3 className="changes__title">
              {g.title}
              {g.key === "rule" && changes.rule_since && changes.rule_since !== changes.previous_session
                ? ` (since ${changes.rule_since})`
                : ""}
            </h3>
            <ul className="changes__items">
              {shown.map((i, n) => line(i.text, i.source, n))}
            </ul>
            {rest.length > 0 && (
              <details className="changes__more">
                <summary>{rest.length} more</summary>
                <ul className="changes__items">
                  {rest.map((i, n) => line(i.text, i.source, n))}
                </ul>
              </details>
            )}
          </section>
        );
      })}
      {!acted && changes.decision_recorded && (
        <p className="changes__quiet">
          No trade, no order for the next open and no refusal at this close. Its decision is
          recorded, so this is a recorded nothing, not a gap.
        </p>
      )}
      {unknown.length > 0 && (
        <div className={`absence absence--${unknownTone} changes__unknown`} role="note">
          <div className="absence__title">What the record does not say</div>
          <ul>
            {unknown.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
