import type { StrategyVersion } from "@/lib/api";

/** A stored version as the API lists it; shared by the builder's screen tests. */
export function storedVersion(overrides: Partial<StrategyVersion> = {}): StrategyVersion {
  return {
    name: "ma_cross_baseline",
    version: 2,
    digest: "739a8248c506",
    parent_digest: "784817cd0b17",
    note: "The 4-hour timeframe was removed.",
    created_at: "2026-11-29T00:00:00+00:00",
    author: "seed, from tradeit.strategy.library",
    summary: "Buys when a stock's 50-day average price crosses above its 200-day average.",
    state: "validated",
    state_label: "Validated",
    runs: true,
    first_gate: { passes: true, findings: 0 },
    fields: [
      { key: "fast", label: "Short average", value: "50 days" },
      { key: "slow", label: "Long average", value: "200 days" },
      { key: "stop", label: "Stop", value: "8% below entry" },
      { key: "mandate", label: "Horizon", value: "swing" },
    ],
    inputs: { fast: 50, slow: 200, stop_pct: "0.08" },
    ...overrides,
  };
}
