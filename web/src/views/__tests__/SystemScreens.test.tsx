import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NAV } from "@/app/nav";
import type { ForwardHealth, Run, SessionDetail, WalkForward, WalkForwardWindow } from "@/lib/api";
import { BacktestsView } from "../BacktestsView";
import { CaptureHealthView } from "../CaptureHealthView";
import { DecisionsView } from "../DecisionsView";
import { SystemView } from "../SystemView";

/**
 * The System screens answer their question first, and never turn a silence in
 * the record into a claim about what happened.
 */

function serve(routes: Record<string, unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      const key = Object.keys(routes)
        .sort((a, b) => b.length - a.length)
        .find((k) => url.includes(k));
      return Promise.resolve(
        key === undefined
          ? ({ ok: false, status: 404, json: () => Promise.resolve({}) } as Response)
          : ({ ok: true, json: () => Promise.resolve(routes[key]) } as Response),
      );
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

const at = (path: string, element: React.ReactNode) =>
  render(<MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>);

/* ---- Backtests --------------------------------------------------------- */

function test(
  scheme: "anchored" | "rolling",
  n: number,
  year: number,
  was: number,
  got: number,
): WalkForwardWindow {
  const edge = was > 0 ? got / was : null;
  return {
    window: `wf-${scheme}-${n}`,
    strategy: "ma_cross_baseline",
    in_sample: { start: "2003-01-02", end: `${year}-01-03`, cagr: was, sharpe: null, max_drawdown_pct: null },
    out_of_sample: { start: `${year}-01-04`, end: `${year + 1}-01-03`, cagr: got, sharpe: null, max_drawdown_pct: null },
    edge_retained: edge,
    unresolved: edge === null ? "no edge" : null,
    clears_bar: edge === null ? null : edge >= 0.5,
  };
}

function yearly(windows: WalkForwardWindow[], extra: Partial<WalkForward> = {}): WalkForward {
  const resolved = windows.filter((w) => w.edge_retained !== null);
  return {
    windows,
    window_count: windows.length,
    resolved_count: resolved.length,
    unresolved_count: windows.length - resolved.length,
    mean_edge_retained: 38.69,
    median_edge_retained: 1.76,
    windows_clearing_bar: resolved.filter((w) => w.clears_bar).length,
    windows_negative: resolved.filter((w) => w.edge_retained! < 0).length,
    smallest_in_sample_cagr: 0.0002,
    distribution_note: "the mean is 38.69 and the median 1.76.",
    mean_clears_bar: true,
    bar: 0.5,
    bar_citation: "ADR-0034",
    unpaired: ["ma_cross_baseline"],
    note: "a ratio",
    ...extra,
  };
}

const run: Run = {
  id: 1,
  name: "ma_cross_baseline",
  status: "completed",
  start: "2003-01-02",
  end: "2019-12-31",
  universe: "A,B",
  is_out_of_sample: false,
  run_manifest_id: 1,
  trades_recorded: 1432,
  trade_count_column: 1432,
  trade_count_disagrees: null,
  statistically_meaningful: true,
  metrics: {
    total_return_pct: 0.99,
    cagr: 0.0415,
    max_drawdown_pct: 0.2506,
    sharpe: 0.285,
    win_rate: 0.52,
    profit_factor: 1.3,
    exposure_pct: null,
    benchmark_return_pct: null,
  },
};

const WINDOWS = [
  test("anchored", 0, 2007, 0.08, -0.01),
  test("rolling", 0, 2007, 0.09, -0.012),
  test("anchored", 1, 2008, 0.07, -0.148),
  test("rolling", 1, 2008, 0.073, -0.148),
  test("anchored", 2, 2009, 0.04, 0.12),
  test("rolling", 2, 2009, -0.02, 0.12),
];

describe("Backtests", () => {
  it("leads with the count, and says how few separate years are behind it", async () => {
    serve({ "/walkforward": yearly(WINDOWS), "/runs": [run] });
    at("/", <BacktestsView />);
    await waitFor(() =>
      expect(
        screen.getByText(/1 of 5 yearly tests kept at least half of what the rules/),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText(/cover only 3 separate years, each tested twice/)).toBeInTheDocument();
  });

  it("shows the mean only inside the folded notes, beside its explanation", async () => {
    // ADR-0038: 38.69 is true and reads as a triumph over a record in which
    // ten tests of twenty-three lost money.
    serve({ "/walkforward": yearly(WINDOWS), "/runs": [run] });
    at("/", <BacktestsView />);
    const mean = await screen.findByText(/the mean is 38\.69/);
    expect(mean.closest("details")).not.toBeNull();
    expect(screen.getAllByText(/38\.69/)).toHaveLength(1);
  });

  it("opens on the worst year, and reads out the year that is pressed", async () => {
    serve({ "/walkforward": yearly(WINDOWS), "/runs": [run] });
    at("/", <BacktestsView />);
    const worst = await screen.findByRole("button", { name: /^2008:/ });
    expect(worst).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/-14\.8% in the year, against \+7\.0% a year over 2003 to 2007/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^2009:/ }));
    expect(screen.getByText(/\+12\.0% in the year, against \+4\.0%.*kept at least half/)).toBeInTheDocument();
    // Losing money before leaves nothing to keep. It is not a failed test.
    expect(screen.getByText(/against -2\.0%.*no earlier gain to keep/)).toBeInTheDocument();
  });

  it("says the yearly tests are in another file rather than that none were run", async () => {
    serve({ "/walkforward": yearly([]), "/runs": [run] });
    at("/", <BacktestsView />);
    await waitFor(() => expect(screen.getByText(/--walkforward/)).toBeInTheDocument());
    expect(screen.getByText("+4.15%")).toBeInTheDocument();
    expect(screen.getByText(/not proof the rules work/)).toBeInTheDocument();
  });
});

/* ---- Past decisions ---------------------------------------------------- */

const DAY = "2019-12-23";

function day(overrides: Partial<SessionDetail> = {}): SessionDetail {
  const score = (instrument_id: number, ticker: string | null) => ({
    instrument_id,
    ticker,
    direction: "long",
    total: 0.0012,
    components: { ma_spread: 0.0012 },
    rank: null,
  });
  return {
    session_date: DAY,
    portfolio_id: 1,
    walkable_end_to_end: false,
    missing: ["executions", "trades"],
    scores: [score(1, "ACCS"), score(2, "ARCB"), score(3, null)],
    orders: [
      {
        client_order_id: "e-1",
        instrument_id: 1,
        ticker: "ACCS",
        side: "buy",
        quantity: "4316",
        status: "new",
        intent: "entry",
        submitted_at: null,
        fills: [{ session_date: "2019-12-24", quantity: "1190", price: "11.8" }],
      },
      {
        client_order_id: "x-9",
        instrument_id: 9,
        ticker: "BBSI",
        side: "sell",
        quantity: "607",
        status: "new",
        intent: "stop_loss",
        submitted_at: null,
        fills: [],
      },
    ],
    refused: [{ instrument_id: 2, ticker: "ARCB", reason: "max_positions" }],
    executions: [],
    journal: [],
    ...overrides,
  };
}

const sessions = { returned: 1, sessions: [{ session_date: DAY, scores: 3 }] };

const row = (name: string) => within(screen.getByRole("link", { name }).closest("li")!);

describe("Past decisions", () => {
  it("says what became of each stock, on the stock's own line", async () => {
    serve({ "/sessions?": sessions, [`/sessions/${DAY}`]: day() });
    at("/", <DecisionsView />);
    await waitFor(() =>
      expect(screen.getByText(/3 stocks gave a buy signal.*bought 1 of them/)).toBeInTheDocument(),
    );
    // A partial fill is not a full one, and it fills the session after.
    expect(row("ACCS").getByText(/Bought 1,190 of 4,316 shares at \$11\.80, Tue,? 24 Dec 2019/)).toBeInTheDocument();
    expect(row("ARCB").getByText(/Passed over\. Already holding the most positions/)).toBeInTheDocument();
    expect(row("BBSI").getByText("Stop-loss hit")).toBeInTheDocument();
  });

  it("calls a silence a silence: no order, no refusal, no fill", async () => {
    // Nobody wrote it down is not the same as nothing happened.
    serve({ "/sessions?": sessions, [`/sessions/${DAY}`]: day() });
    at("/", <DecisionsView />);
    await screen.findByText(/3 stocks gave a buy signal/);
    expect(row("Stock #3").getByText(/why it was not bought is unknown/)).toBeInTheDocument();
    expect(row("BBSI").getByText(/ordered, with no fill recorded/)).toBeInTheDocument();
  });

  it("keeps the horizons apart, and gives a reason for one never tested", async () => {
    serve({
      "/instruments/1/panel": {
        instrument_id: 1,
        horizons: {
          swing: [{ session_date: DAY, timeframe: "1d", direction: "long", total: 0.1, components: { ma_spread: 0.1 } }],
          retirement: [{ session_date: DAY, timeframe: "1d", direction: "long", total: 0.2, components: { ma_spread: 0.2 } }],
        },
        absent: { day: "no intraday corpus exists" },
        note: "",
        unrecorded_horizon_rows: 0,
        horizons_not_recorded: null,
      },
      "/instruments": {
        returned: 1,
        note: "",
        instruments: [
          { instrument_id: 1, ticker: "ACCS", ticker_note: null, scores: 2, first_session: DAY, last_session: DAY, horizons: [] },
        ],
      },
    });
    at("/?stock=1", <DecisionsView />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Swing 1" })).toBeInTheDocument());
    const order = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(order).toEqual(["Swing 1", "Retirement 1"]);
    expect(screen.getByText(/No intraday corpus exists/)).toBeInTheDocument();
  });

  it("can be left without taking the next screen down", async () => {
    serve({ "/sessions?": sessions, [`/sessions/${DAY}`]: day() });
    const { unmount } = at("/", <DecisionsView />);
    await screen.findByText(/3 stocks gave a buy signal/);
    expect(() => unmount()).not.toThrow();
  });
});

/* ---- Data health ------------------------------------------------------- */

const capture = (overrides: Partial<ForwardHealth> = {}): ForwardHealth => ({
  available: true,
  asks: 100,
  last_session: "2026-12-14",
  age_days: 0.1,
  stale: false,
  stale_after_days: 4,
  missed_count: 0,
  missed_sessions: [],
  symbols: 198,
  sessions: 38,
  interpretable_asks: 100,
  silent_observations: 3,
  ...overrides,
});

describe("Data health", () => {
  it("says prices are current when nothing was missed", async () => {
    serve({ "/forward/health": capture() });
    at("/", <CaptureHealthView />);
    await waitFor(() =>
      expect(screen.getByText(/Prices are up to date, to the close of Mon,? 14 Dec 2026/)).toBeInTheDocument(),
    );
  });

  it("never reads as up to date with a day missing or the run stopped", async () => {
    serve({ "/forward/health": capture({ missed_count: 1, missed_sessions: ["2026-12-15"] }) });
    const { unmount } = at("/", <CaptureHealthView />);
    await waitFor(() => expect(screen.getByText(/1 trading day is missing since/)).toBeInTheDocument());
    expect(screen.getByText("Missing: 15 Dec 2026")).toBeInTheDocument();
    expect(screen.queryByText(/up to date/)).toBeNull();
    unmount();
    vi.unstubAllGlobals();

    serve({ "/forward/health": capture({ stale: true, age_days: 6 }) });
    at("/", <CaptureHealthView />);
    await waitFor(() => expect(screen.getByText(/appears to have stopped/)).toBeInTheDocument());
    expect(screen.queryByText(/up to date/)).toBeNull();
  });
});

/* ---- System ------------------------------------------------------------ */

describe("System", () => {
  it("links every System screen, each saying what it is for", () => {
    render(
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<SystemView />} />
        </Routes>
      </MemoryRouter>,
    );
    const items = NAV.find((g) => g.label === "System")!.items;
    for (const item of items) {
      expect(item.hint, item.label).toBeTruthy();
      expect(screen.getByRole("link", { name: new RegExp(`^${item.label}`) })).toBeInTheDocument();
    }
  });
});
