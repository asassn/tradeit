import { formatFigure } from "@/components/Figure";
import type { OpportunityRow } from "@/lib/api";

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
