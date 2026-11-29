/**
 * The worst fall from a running peak: the index it peaked at, the index it
 * bottomed at, and the fall as a fraction (-0.12 is 12% down). Null when the
 * series never closed below an earlier high. The peak is the one *before* the
 * trough, so a later, higher peak never moves an earlier fall.
 */
export function worstFall(
  values: number[],
): { from: number; to: number; fall: number } | null {
  let peak = 0;
  let worst: { from: number; to: number; fall: number } | null = null;
  values.forEach((v, i) => {
    if (v > values[peak]!) peak = i;
    const fall = v / values[peak]! - 1;
    if (fall < 0 && (worst === null || fall < worst.fall)) {
      worst = { from: peak, to: i, fall };
    }
  });
  return worst;
}
