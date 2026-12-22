/**
 * Text from the record, without the repository's cross-references.
 *
 * The API's sentences cite decision records ("(ADR-0040)"), which is right in
 * a document and noise on a screen: on 2026-12-08 the owner could not tell
 * what the app did, and a code in brackets explains nothing to a reader who
 * has not read it (docs/UI_OVERHAUL_2026-12-08.md). The sentence is otherwise
 * shown exactly as the record words it.
 */
export function withoutRefs(text: string): string {
  return text.replace(/\s*\((?:ADR|see ADR)-?\s?\d{4}[^)]*\)/g, "").replace(/\s+\./g, ".");
}

/**
 * A portfolio's name as a reader says it: the record's key "swing-paper" is
 * the "Swing portfolio". The key stays in the record and the API; it was on
 * screen in two places until 2026-12-08.
 */
export function portfolioName(key: string): string {
  const horizon = key.split("-")[0] || key;
  return `${horizon.charAt(0).toUpperCase()}${horizon.slice(1)} portfolio`;
}

/** A backtest's recorded strategy name, as the Strategies screen titles it. */
export function strategyName(key: string): string {
  if (key === "ma_cross_baseline") return "Moving-average baseline";
  const words = key.replace(/_/g, " ");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

/** A horizon's reason for being idle, without repeating that it is idle. */
export function idleReason(text: string): string {
  const plain = withoutRefs(text).replace(/^not running:\s*/i, "");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

/**
 * An SEC industry title in sentence case: "PHARMACEUTICAL PREPARATIONS" reads
 * as "Pharmaceutical preparations". The API keeps the SEC's capitals verbatim;
 * only the screen sets them in sentence case. "NEC" (not elsewhere classified)
 * is the SEC's abbreviation and stays as written.
 */
export function industryName(title: string | null | undefined, code?: number): string {
  if (!title) return code === undefined ? "No industry code on record" : `SEC code ${code}`;
  const lower = title.toLowerCase().replace(/\bnec\b/g, "NEC");
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}
