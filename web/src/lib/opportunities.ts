import { formatFigure } from "@/components/Figure";
import type { OpportunityGroup, OpportunityRow } from "@/lib/api";
import { sessionDay } from "@/lib/dates";
import { reasonsText } from "@/lib/reasons";

/** "2.1% above the 200-day": the rule's own measure, signed in words. */
export function gapText(gap: number | null, slow: number): string {
  if (gap === null) return "no averages";
  const size = formatFigure(Math.abs(gap), "percent", 1);
  if (Math.abs(gap) < 0.0005) return `at the ${slow}-day`;
  return `${size} ${gap > 0 ? "above" : "below"} the ${slow}-day`;
}

/**
 * Volatility as evidence, in both directions. "Quieter than" is the share of
 * the other watched stocks that moved more; the half-way point is where the
 * evidence turns from for to against, which is a position in the universe on
 * this day and not a threshold anyone chose.
 */
export function volatility(
  row: OpportunityRow,
): { good: boolean; short: string; text: string } | null {
  const q = row.quieter_than;
  if (q === null || row.volatility_60 === null) return null;
  const good = q >= 0.5;
  const share = Math.round((good ? q : 1 - q) * 100);
  const short = good ? `quieter than ${share}%` : `noisier than ${share}%`;
  return {
    good,
    short,
    text: good
      ? `Quieter than ${share}% of the stocks watched; lower volatility has predicted higher returns.`
      : `Noisier than ${share}% of the stocks watched; higher volatility has predicted lower returns.`,
  };
}

const day = (iso: string) => sessionDay(iso, false);

/** Above the line, the signal included: the side of it a reading is on. */
const sideOf = (g: OpportunityGroup) =>
  g === "signalled" || g === "above" ? "above" : g === "below" ? "below" : null;

/**
 * One line on how a stock has moved against the line over its recorded trail,
 * or null when the trail has nothing to say (one reading, or not considered).
 *
 * Read only from the recorded trail, so "since" never reaches past where the
 * record begins: a stock above at every recorded close is said to be, from
 * `recordFrom`, not "for months".
 */
export function trailText(row: OpportunityRow, recordFrom: string): string | null {
  const trail = row.trail;
  const side = sideOf(row.group);
  const before = row.signalled_before
    ? ` Last signalled at the ${day(row.signalled_before)} close.`
    : "";
  const alone = before.trim() || null;
  if (side === null || trail.length < 2) return alone;

  const first = trail[0]!;
  const at = `the ${day(first.session)} close`;
  const then = first.gap === null ? null : formatFigure(Math.abs(first.gap), "percent", 1);

  // A signal is a crossing at this close: where it came from is the news.
  if (row.group === "signalled") {
    if (then === null || sideOf(first.group) !== "below") return alone;
    return `Was ${then} below at ${at}.${before}`;
  }

  // The run of closes on this side of the line, ending at this one.
  let run = 0;
  for (let i = trail.length - 1; i >= 0 && sideOf(trail[i]!.group) === side; i--) run++;
  if (run < trail.length) {
    const turned = trail[trail.length - run]!.session;
    return side === "below"
      ? `Fell back below at the ${day(turned)} close.${before}`
      : `Above since the ${day(turned)} close.${before}`;
  }
  if (side === "above") {
    const from =
      first.session === recordFrom
        ? `every recorded close since ${day(recordFrom)}`
        : `each of the last ${trail.length} closes`;
    return `Above at ${from}.${before}`;
  }
  // Below throughout: nearing the line or leaving it.
  if (then === null || row.gap === null || first.gap === null) return alone;
  const moved = row.gap - first.gap;
  if (Math.abs(moved) < 0.0005) return `About as near as at ${at}, ${then} below.${before}`;
  return `${moved > 0 ? "Nearer" : "Further"} than at ${at}, when it was ${then} below.${before}`;
}

/** What one reading in a trail was, in words, for the strip's label. */
export const READING_WORD: Record<OpportunityGroup, string> = {
  signalled: "signalled",
  above: "above",
  below: "below",
  not_considered: "not considered",
};

/**
 * The evidence for and against a stock at one close, in words, from what the
 * system recorded: the rule's own signal, volatility (the one measured signal
 * that survives, in both directions), a refusal and its reasons, and a missing
 * price. Shared by Opportunities and the stock page so the two say the same.
 */
export function forAndAgainst(
  row: OpportunityRow,
  rule: { fast: number; slow: number },
): { forIt: string[]; against: string[] } {
  const forIt: string[] = [];
  const against: string[] = [];
  if (row.group === "signalled") {
    forIt.push(
      `The rule's buy signal: the ${rule.fast}-day average crossed above the ${rule.slow}-day.`,
    );
  }
  const vol = volatility(row);
  if (vol) (vol.good ? forIt : against).push(vol.text);
  if (row.book?.kind === "refused") {
    against.push(`The book refused it: ${reasonsText(row.book.reasons).toLowerCase()}.`);
  }
  if (!row.printed) against.push("No price at this close; the averages are from an earlier one.");
  return { forIt, against };
}
