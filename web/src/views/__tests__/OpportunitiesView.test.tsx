import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OpportunitiesPayload, OpportunityBook, OpportunityRow } from "@/lib/api";
import { OpportunitiesView } from "../OpportunitiesView";

function row(overrides: Partial<OpportunityRow> = {}): OpportunityRow {
  return {
    instrument_id: 1,
    ticker: "CSL",
    group: "below",
    close: 100,
    printed: true,
    gap: -0.01,
    sessions_held: 200,
    volatility_60: 0.3,
    quieter_than: 0.5,
    excluded: null,
    book: null,
    ...overrides,
  };
}

function observed(rows: OpportunityRow[]): OpportunityBook {
  return {
    name: "swing-paper",
    mode: "paper",
    observed: true,
    session: "2026-11-27",
    sessions_behind: 0,
    watched: rows.length,
    rows,
  };
}

function show(portfolios: OpportunityBook[], status = 200) {
  const body: OpportunitiesPayload = {
    available: true,
    rule: {
      fast: 50,
      slow: 200,
      stop_pct: 0.08,
      text: "Buys when a stock's 50-day average price crosses above its 200-day average.",
    },
    caveat: "No strategy here has a proven edge (ADR-0040).",
    horizons: { day: "Not running: needs intraday prices.", retirement: "Not running: no strategy." },
    portfolios,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve({
        ok: status === 200,
        status,
        json: () =>
          Promise.resolve(status === 200 ? body : { detail: "no paper book is attached" }),
      } as Response),
    ),
  );
  return render(
    <MemoryRouter>
      <OpportunitiesView />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OpportunitiesView", () => {
  it("says the rule is unproven before anything else, and keeps every horizon", async () => {
    show([observed([row()])]);
    await waitFor(() => expect(screen.getByText(/No strategy here has a proven edge/)).toBeTruthy());
    expect(screen.getByText("Not running: needs intraday prices.")).toBeTruthy();
    expect(screen.getByText("Not running: no strategy.")).toBeTruthy();
    expect(screen.getByText(/at the 2026-11-27 close/)).toBeTruthy();
  });

  it("gives a signalled stock its reasons for and against, in words", async () => {
    show([
      observed([
        row({
          ticker: "AIG",
          group: "signalled",
          gap: 0.004,
          quieter_than: 0.2,
          book: { kind: "refused", stage: "risk", reasons: ["portfolio_heat"] },
        }),
      ]),
    ]);
    await waitFor(() => expect(screen.getByText("AIG")).toBeTruthy());
    expect(screen.getByText(/The rule's buy signal: the 50-day average crossed above/)).toBeTruthy();
    // Noisier than 80% is evidence against, not a neutral number.
    expect(screen.getByText(/Noisier than 80% of the stocks watched/)).toBeTruthy();
    expect(
      screen.getByText(/The book refused it: total risk across holdings is at its limit/),
    ).toBeTruthy();
    expect(screen.getByText("refused")).toBeTruthy();
  });

  it("says what the book did with a stock it bought", async () => {
    show([observed([row({ group: "signalled", gap: 0.002, book: { kind: "bought" } })])]);
    await waitFor(() => expect(screen.getByText("book buys at the next open")).toBeTruthy());
    expect(screen.getByText("Nothing recorded against it.")).toBeTruthy();
  });

  it("says no stock signalled rather than leaving the section blank", async () => {
    show([observed([row()])]);
    await waitFor(() => expect(screen.getByText("Signalled at the last close · 0")).toBeTruthy());
    expect(screen.getByText(/No stock's 50-day average crossed above its 200-day/)).toBeTruthy();
  });

  it("shows the nearest stocks first, and the rest on request", async () => {
    const below = Array.from({ length: 15 }, (_, n) =>
      row({ instrument_id: n + 1, ticker: `T${n + 1}`, gap: -0.001 * (n + 1) }),
    );
    show([observed(below)]);
    await waitFor(() => expect(screen.getByText("T1")).toBeTruthy());
    expect(screen.queryByText("T15")).toBeNull();
    expect(screen.getByText("0.1% below the 200-day")).toBeTruthy();
    fireEvent.click(screen.getByText("Show all 15"));
    expect(screen.getByText("T15")).toBeTruthy();
  });

  it("names why a stock was not considered", async () => {
    show([
      observed([
        row({ ticker: "MPU", group: "not_considered", excluded: "an unexplained 17.20x move" }),
        row({ instrument_id: 2, ticker: "PCAR", group: "not_considered", sessions_held: 139 }),
      ]),
    ]);
    await waitFor(() => expect(screen.getByText("Not considered · 2")).toBeTruthy());
    expect(screen.getByText(/not shown to the rule — an unexplained 17.20x move/)).toBeTruthy();
    expect(screen.getByText(/only 139 of the 200 sessions/)).toBeTruthy();
  });

  it("says a book with no reading has none, not that the market is empty", async () => {
    show([
      {
        name: "swing-paper",
        mode: "paper",
        observed: false,
        note: "the nightly run has not recorded what the rule saw for this book yet",
      },
    ]);
    await waitFor(() => expect(screen.getByText(/Nothing recorded for swing-paper yet/)).toBeTruthy());
    expect(screen.queryByText(/Closest to a signal/)).toBeNull();
  });

  it("names the missing flag when no paper book is attached", async () => {
    show([], 501);
    await waitFor(() => expect(screen.getByText(/start the dashboard with --paper/)).toBeTruthy());
  });
});
