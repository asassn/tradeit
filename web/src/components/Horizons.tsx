import { Switch } from "@/components/Primitives";
import { idleReason } from "@/lib/plain";
import "./Horizons.css";

const NAMES: Record<string, string> = { day: "Day", swing: "Swing", retirement: "Retirement" };

/**
 * The horizons with nothing running, in one line under the ones that run.
 *
 * Until 2026-12-08 Opportunities, Strategies and every stock page opened on
 * three equal boxes, two of which said "Not running" -- so two-thirds of the
 * first thing a reader saw was about what does not exist
 * (docs/UI_OVERHAUL_2026-12-08.md). The horizons stay apart and each keeps
 * the system's own words for why it is idle; they are no longer given the
 * same space as the ones that do something.
 *
 * **It lists what the server says is idle, and nothing else.** It named Day
 * and Retirement itself until 2026-12-15, so once Retirement began running it
 * went on saying "Not running yet: Retirement, running on paper".
 *
 * Rejected: hiding them. A reader who never learns there are three horizons
 * would take the others' reading for the system's whole view of a stock.
 */
export function OtherHorizons({ idle }: { idle: Record<string, string> }) {
  const entries = Object.entries(idle);
  if (entries.length === 0) return null;
  return (
    <div className="horizons-off" role="note" aria-label="Horizons not running">
      <span className="horizons-off__lead">Not running</span>
      {entries.map(([key, why]) => (
        <span className="horizons-off__item" key={key}>
          <span className="horizons-off__name">{NAMES[key] ?? key}</span>
          <span className="horizons-off__why">{idleReason(why)}</span>
        </span>
      ))}
    </div>
  );
}

export type RunningHorizon = "swing" | "retirement";

/**
 * Swing or Retirement, one at a time. The same control on every screen that
 * has both, because they are separate portfolios with separate rules and a
 * page that mixed them would read as one view of the market.
 */
export function HorizonSwitch({
  value,
  onPick,
}: {
  value: RunningHorizon;
  onPick: (horizon: RunningHorizon) => void;
}) {
  return (
    <Switch
      label="Horizon"
      value={value}
      options={[
        ["swing", "Swing"],
        ["retirement", "Retirement"],
      ]}
      onPick={onPick}
    />
  );
}
