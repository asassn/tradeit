import { render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StrategiesPayload, Strategy } from "@/lib/api";
import { StrategiesView } from "../StrategiesView";
import { storedVersion } from "./strategyFixtures";

const RUNGS = [
  "Draft",
  "Validated",
  "Backtesting",
  "Out-of-sample",
  "Paper trading",
  "Eligible for capital",
  "Live",
];

function strategy(overrides: Partial<Strategy> = {}): Strategy {
  return {
    name: "ma_cross_baseline",
    title: "Moving-average baseline",
    mandate: "swing",
    summary: "Buys when a stock's 50-day average crosses above its 200-day.",
    purpose: "A hurdle and a machinery exercise, never a candidate.",
    version: 1,
    digest: "784817cd0b17aaaa",
    parameters: [{ label: "Short average", value: "50 days" }],
    state: "draft",
    state_label: "Draft",
    standing: "No promotion has been recorded.",
    ladder: RUNGS.map((label, i) => ({
      state: label.toLowerCase(),
      label,
      needs: `needs ${label}`,
      reached: i === 0,
      current: i === 0,
    })),
    next: { state: "validated", label: "Validated", needs: "Everything it refers to exists." },
    first_gate: {
      passes: false,
      findings: [
        {
          defect: "timeframe_outside_mandate",
          subject: "timeframes.intraday_enabled/4h",
          detail: "the swing mandate admits ['1d']",
        },
      ],
    },
    history: [],
    findings: [
      {
        source: "docs/RESEARCH_FRONTIER_2026-11-21.md",
        recorded: "2026-11-21",
        text: "It earned 1.70% a year: less than cash.",
        caveat: "Measured on the copy of the rule that read splits as falls.",
      },
    ],
    runs_in: [
      {
        name: "swing-paper",
        attached: true,
        found: true,
        mode: "paper",
        inception_date: "2026-11-27",
        sessions_recorded: 0,
        first_session: null,
        last_session: null,
        initial_capital: 100000,
        equity: null,
      },
    ],
    ...overrides,
  };
}

function show(strategies: Strategy[], extra: Partial<StrategiesPayload> = {}) {
  const body: StrategiesPayload = {
    available: true,
    strategies,
    unserved: { day: "Not running: needs intraday prices.", retirement: "No strategy defined." },
    not_built: ["Testing a version from this screen: designed (ADR-0041), not built."],
    store: { attached: true, writable: false, problems: [] },
    versions: {},
    trial_cost: {
      available: true,
      recorded: 146,
      next_trial: 147,
      hurdle_now: 2.661,
      hurdle_next: 2.6633,
      source: "docs/SIGNAL_SCOREBOARD.md §61",
    },
    not_composable: [],
    ...extra,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response)),
  );
  return render(
    <MemoryRouter>
      <StrategiesView />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StrategiesView", () => {
  it("marks the recorded stage, and only that one, on the whole ladder", async () => {
    show([strategy()]);
    const ladder = await screen.findByRole("list", { name: /Stages on the way to real money/ });
    const rungs = within(ladder).getAllByRole("listitem");
    expect(rungs.map((r) => r.textContent)).toEqual(RUNGS);
    expect(rungs.filter((r) => r.getAttribute("aria-current") === "step")).toHaveLength(1);
    expect(rungs[0]!.getAttribute("aria-current")).toBe("step");
    expect(screen.getByText(/No promotion has been recorded/)).toBeTruthy();
    expect(screen.getByText(/Next, validated: Everything it refers to exists/)).toBeTruthy();
  });

  it("shows the first gate failing, in words, with the check's own text one click away", async () => {
    show([strategy()]);
    await waitFor(() => expect(screen.getByText(/Fails, with 1 finding/)).toBeTruthy());
    expect(screen.getByText(/Turns on a timeframe its horizon does not allow/)).toBeTruthy();
    expect(screen.getByText("timeframes.intraday_enabled/4h")).toBeTruthy();
  });

  it("says what a new version changed and which version it replaced", async () => {
    show([
      strategy({
        version: 2,
        revision: "Version 2: the 4-hour timeframe was removed.",
        parent_digest: "784817cd0b17eb7e",
      }),
    ]);
    await waitFor(() => expect(screen.getByText(/the 4-hour timeframe was removed/)).toBeTruthy());
    expect(screen.getByText(/Replaced version 1 \(784817cd\)/)).toBeTruthy();
  });

  it("carries a finding's caveat beside it, and where it is written down", async () => {
    show([strategy()]);
    await waitFor(() => expect(screen.getByText(/less than cash/)).toBeTruthy());
    expect(screen.getByText(/read splits as falls/)).toBeTruthy();
    expect(screen.getByText(/docs\/RESEARCH_FRONTIER_2026-11-21.md, 2026-11-21/)).toBeTruthy();
  });

  it("says a paper book with nothing recorded has nothing recorded", async () => {
    show([strategy()]);
    await waitFor(() =>
      expect(screen.getByText(/set up to decide from 2026-11-27; no session recorded yet/)).toBeTruthy(),
    );
  });

  it("keeps every horizon, and lists what the builder cannot do yet", async () => {
    show([strategy()]);
    await waitFor(() => expect(screen.getByText("Not running: needs intraday prices.")).toBeTruthy());
    expect(screen.getByText("No strategy defined.")).toBeTruthy();
    expect(screen.getByText(/Testing a version from this screen/)).toBeTruthy();
  });

  it("lists every stored version newest first, each with what can be done with it", async () => {
    const v1 = storedVersion({
      version: 1,
      digest: "784817cd0b17",
      parent_digest: null,
      state: "draft",
      state_label: "Draft",
      runs: false,
      first_gate: { passes: false, findings: 1 },
    });
    const v2 = storedVersion();
    show([strategy({ digest: v2.digest })], { versions: { ma_cross_baseline: [v1, v2] } });
    await waitFor(() => expect(screen.getByText("Version 2")).toBeTruthy());
    const rows = screen.getAllByText(/^Version [12]$/).map((n) => n.textContent);
    expect(rows).toEqual(["Version 2", "Version 1"]);
    expect(screen.getByText("the nightly run uses this one")).toBeTruthy();
    expect(screen.getByText("fails the first gate")).toBeTruthy();
    const drafts = screen.getAllByText("New draft from this") as HTMLAnchorElement[];
    expect(drafts[0]!.getAttribute("href")).toBe("/strategies/new?from=739a8248c506");
    // The one that runs is compared with its parent; the other with the one that runs.
    expect(screen.getByText("Compare with version 1").getAttribute("href")).toBe(
      "/strategies/compare?a=739a8248c506&b=784817cd0b17",
    );
    expect(screen.getByText("Compare with version 2")).toBeTruthy();
  });

  it("says what testing would cost before anything can be tested", async () => {
    show([strategy()]);
    await waitFor(() => expect(screen.getByText("trial 147")).toBeTruthy());
    expect(screen.getByText(/must clear \|t\| > 2.6633/)).toBeTruthy();
    expect(screen.getByText(/Testing from this screen is not built yet/)).toBeTruthy();
  });

  it("names a strategy file it could not read", async () => {
    show([strategy()], {
      store: {
        attached: true,
        writable: false,
        problems: [{ file: "v2-739a8248c506.json", reason: "edited in place" }],
      },
    });
    await waitFor(() => expect(screen.getByText("1 strategy file could not be read")).toBeTruthy());
    expect(screen.getByText("v2-739a8248c506.json")).toBeTruthy();
  });
});
