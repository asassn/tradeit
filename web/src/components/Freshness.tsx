import { Pill } from "@/components/Primitives";

/**
 * How old a dated figure is, in words a reader takes in at a glance.
 *
 * The count comes from the server, which measures it on the exchange calendar
 * (`tradeit.api.freshness`): weekends and holidays are not "behind", and a
 * session whose bars are not due yet is not counted. A date shown without its
 * age is how a twelve-week-old price came to sit under an axis labelled
 * "today".
 */
export function sessionsOld(sessions: number): string {
  if (sessions <= 0) return "current";
  if (sessions === 1) return "1 trading day old";
  if (sessions < 10) return `${sessions} trading days old`;
  if (sessions < 250) return `about ${Math.round(sessions / 5)} weeks old`;
  const years = Math.round(sessions / 252);
  return `about ${years} year${years === 1 ? "" : "s"} old`;
}

/** A warning tag when the figure is behind, and nothing when it is current. */
export function Age({ sessions }: { sessions: number | null | undefined }) {
  if (sessions === null || sessions === undefined || sessions <= 0) return null;
  return <Pill tone="warning">{sessionsOld(sessions)}</Pill>;
}
