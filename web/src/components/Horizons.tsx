import { idleReason } from "@/lib/plain";
import "./Horizons.css";

/**
 * The horizons with nothing running, in one line under the one that runs.
 *
 * Until 2026-12-08 Opportunities, Strategies and every stock page opened on
 * three equal boxes, two of which said "Not running" -- so two-thirds of the
 * first thing a reader saw was about what does not exist
 * (docs/UI_OVERHAUL_2026-12-08.md). The horizons stay apart and each keeps
 * the system's own words for why it is idle; they are no longer given the
 * same space as the one that does something.
 *
 * Rejected: hiding them. A reader who never learns there are three horizons
 * would take Swing's reading for the system's whole view of a stock, which
 * is the universal verdict this architecture exists to prevent.
 */
export function OtherHorizons({
  day,
  retirement,
}: {
  day: string | undefined;
  retirement: string | undefined;
}) {
  return (
    <div className="horizons-off" role="note" aria-label="Horizons not running">
      <span className="horizons-off__lead">Not running yet</span>
      <span className="horizons-off__item">
        <span className="horizons-off__name">Day</span>
        <span className="horizons-off__why">{idleReason(day ?? "No strategy serves this horizon.")}</span>
      </span>
      <span className="horizons-off__item">
        <span className="horizons-off__name">Retirement</span>
        <span className="horizons-off__why">
          {idleReason(retirement ?? "No strategy serves this horizon.")}
        </span>
      </span>
    </div>
  );
}
