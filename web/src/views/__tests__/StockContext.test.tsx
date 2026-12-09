import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OpportunityRow, PaperHoldingOf, StockHorizons } from "@/lib/api";
import { StockContext } from "../StockContext";

const RULE = { fast: 50, slow: 200, stop_pct: 0.08, text: "Buys on a 50/200 crossover." };

function row(overrides: Partial<OpportunityRow> = {}): OpportunityRow {
  return {
    instrument_id: 7,
    ticker: "BBWI",
    group: "below",
    close: 18,
    printed: true,
    gap: -0.002,
    sessions_held: 250,
    volatility_60: 0.4,
    quieter_than: 0.13,
    excluded: null,
    book: null,
    trail: [
      { session: "2026-11-30", group: "below", gap: -0.008 },
      { session: "2026-12-03", group: "below", gap: -0.002 },
    ],
    signalled_before: null,
    ...overrides,
  };
}

const BOOK: PaperHoldingOf = {
  name: "swing-paper",
  mode: "paper",
  last_session: "2026-12-03",
  held: null,
  times_closed: 0,
  last_closed_on: null,
  last_refused: null,
};

function show(reading: Partial<StockHorizons["portfolios"][number]> | null, book = BOOK, status = 200) {
  const horizons: StockHorizons = {
    rule: RULE,
    caveat: "No strategy here has a proven edge (ADR-0040).",
    horizons: { day: "Not running: needs intraday prices.", retirement: "Not running: no strategy." },
    portfolios:
      reading === null
        ? []
        : [
            {
              name: "swing-paper",
              observed: true,
              session: "2026-12-03",
              sessions_behind: 0,
              record_from: "2026-11-30",
              watched: 195,
              row: row(),
              ...reading,
            } as StockHorizons["portfolios"][number],
          ],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve({
        ok: status === 200,
        status,
        json: () =>
          Promise.resolve(
            status === 200
              ? { available: true, security_id: 7, portfolios: [book], horizons }
              : { detail: "no paper book is attached" },
          ),
      } as Response),
    ),
  );
  render(
    <MemoryRouter>
      <StockContext securityId="7" />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StockContext", () => {
  it("gives the swing rule's reading of this stock, with its trail and evidence", async () => {
    show({});
    await waitFor(() => expect(screen.getByText(/No signal: its 50-day average is 0.2% below/)).toBeTruthy());
    expect(screen.getByText(/Nearer than at the Mon 30 Nov close/)).toBeTruthy();
    expect(screen.getByText(/Noisier than 87% of the stocks watched/)).toBeTruthy();
    expect(screen.getByText(/The book has never bought or refused it/)).toBeTruthy();
    expect(screen.getByText(/Ask why, at the Thu 3 Dec close/).getAttribute("href")).toBe(
      "/ask?session=2026-12-03&instrument=7",
    );
    expect(screen.getByText(/No strategy here has a proven edge/)).toBeTruthy();
  });

  it("keeps the three horizons apart, each in the system's own words", async () => {
    show({});
    await waitFor(() => expect(screen.getByText("Needs intraday prices.")).toBeTruthy());
    expect(screen.getByText("No strategy.")).toBeTruthy();
    // Apart: each horizon is named once, on its own. Since 2026-12-08 the one
    // that runs comes first and the two idle ones share a line under it, so
    // the invariant is the set, not the left-to-right order.
    expect(
      screen
        .getAllByText(/^(Day|Swing|Retirement)$/)
        .map((n) => n.textContent)
        .sort(),
    ).toEqual(["Day", "Retirement", "Swing"]);
  });

  it("says a stock the rule does not watch is not watched, not below the line", async () => {
    show({ row: null });
    await waitFor(() =>
      expect(screen.getByText(/Not watched: the swing rule watches 195 stocks/)).toBeTruthy(),
    );
    expect(screen.queryByText(/Ask why/)).toBeNull();
  });

  it("shows a signal, a refusal and a holding as the record has them", async () => {
    show(
      {
        row: row({
          group: "signalled",
          gap: 0.002,
          book: { kind: "refused", stage: "risk", reasons: ["portfolio_heat"] },
        }),
      },
      {
        ...BOOK,
        held: {
          quantity: 50,
          average_entry_price: 124.54,
          stop_price: 114.58,
          opened_on: "2026-12-02",
        },
      },
    );
    await waitFor(() => expect(screen.getByText(/Signalled: its 50-day average crossed/)).toBeTruthy());
    expect(screen.getByText(/The rule's buy signal/)).toBeTruthy();
    expect(screen.getByText(/The book refused it: total risk across holdings is at its limit/)).toBeTruthy();
    expect(screen.getByText(/Holds 50 shares since 2026-12-02/)).toBeTruthy();
  });

  it("says why a stock was not considered", async () => {
    show({ row: row({ group: "not_considered", excluded: "an unexplained 17.20x move", trail: [] }) });
    await waitFor(() =>
      expect(screen.getByText("Not considered: an unexplained 17.20x move.")).toBeTruthy(),
    );
  });

  it("says a book with no reading has none", async () => {
    show({ observed: false, note: "the nightly run has not recorded what the rule saw" } as never);
    await waitFor(() =>
      expect(screen.getByText("The nightly run has not recorded what the rule saw.")).toBeTruthy(),
    );
  });

  it("names the missing flag when no paper book is attached", async () => {
    show({}, BOOK, 501);
    await waitFor(() => expect(screen.getByText(/Start the dashboard with --paper/)).toBeTruthy());
  });
});
