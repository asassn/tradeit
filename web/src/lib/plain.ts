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

/** A horizon's reason for being idle, without repeating that it is idle. */
export function idleReason(text: string): string {
  const plain = withoutRefs(text).replace(/^not running:\s*/i, "");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}
