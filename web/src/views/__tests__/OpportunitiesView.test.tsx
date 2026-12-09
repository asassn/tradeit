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
    trail: [],
    signalled_before: null,
    ...overrides,
  };
}

function observed(rows: OpportunityRow[], session = "2026-11-27"): OpportunityBook {
  return {
    name: "swing-paper",
    mode: "paper",
    observed: true,
    session,
    latest: session === "2026-11-27",
    sessions: ["2026-11-27", "2026-11-26", "2026-11-25", "2026-11-24"],
    record_from: "2026-11-24",
    sessions_behind: 0,
    watched: rows.length,
    rows,
  };
}

function show(
  portfolios: OpportunityBook[] | ((url: string) => OpportunityBook[]),
  status = 200,
  entry = "/",
) {
  const body = (url: string): OpportunitiesPayload => ({
    available: true,
    rule: {
      fast: 50,
      slow: 200,
      stop_pct: 0.08,
      text: "Buys when a stock's 50-day average price crosses above its 200-day average.",
    },
    caveat: "No strategy here has a proven edge (ADR-0040).",
    horizons: { day: "Not running: needs intraday prices.", retirement: "Not running: no strategy." },
    portfolios: typeof portfolios === "function" ? portfolios(url) : portfolios,
  });
  const fetch = vi.fn((url: string) =>
    Promise.resolve({
      ok: status === 200,
      status,
      json: () =>
        Promise.resolve(status === 200 ? body(url) : { detail: "no paper book is attached" }),
    } as Response),
  );
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter initialEntries={[entry]}>
      <OpportunitiesView />
    </MemoryRouter>,
  );
  return fetch;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OpportunitiesView", () => {
  it("says the rule is unproven before anything else, and keeps every horizon", async () => {
    show([observed([row()])]);
    await waitFor(() => expect(screen.getByText(/No strategy here has a proven edge/)).toBeTruthy());
    // Each idle horizon is still named, with the system's reason, under one
    // "Not running yet" heading rather than repeating it in each reason.
    expect(screen.getByText("Not running yet")).toBeTruthy();
    expect(screen.getByText("Needs intraday prices.")).toBeTruthy();
    expect(screen.getByText("No strategy.")).toBeTruthy();
    expect(screen.getByText("at the close of")).toBeTruthy();
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("2026-11-27");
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
    await waitFor(() => expect(screen.getByRole("heading", { name: "Signalled at the last close 0" })).toBeTruthy());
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
    await waitFor(() => expect(screen.getByRole("heading", { name: "Not considered 2" })).toBeTruthy());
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

  it("says from the recorded trail whether a stock is nearing the line", async () => {
    const trail = [
      { session: "2026-11-24", group: "below" as const, gap: -0.03 },
      { session: "2026-11-25", group: "below" as const, gap: -0.02 },
      { session: "2026-11-26", group: "below" as const, gap: -0.015 },
      { session: "2026-11-27", group: "below" as const, gap: -0.01 },
    ];
    show([observed([row({ trail })])]);
    await waitFor(() => expect(screen.getByText("CSL")).toBeTruthy());
    expect(screen.getByText(/Nearer than at the Tue 24 Nov close, when it was 3.0% below/)).toBeTruthy();
    // The picture carries every reading in words.
    const bars = screen.getByRole("img", { name: /Recorded closes, oldest first/ });
    expect(bars.getAttribute("aria-label")).toMatch(/24 Nov: 3.0% below;.*27 Nov: 1.0% below/);
  });

  it("names how long a stock has been above only as far back as the record goes", async () => {
    const above = (session: string) => ({ session, group: "above" as const, gap: 0.05 });
    show([
      observed([
        row({
          group: "above",
          gap: 0.05,
          trail: ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"].map(above),
          signalled_before: "2026-11-20",
        }),
      ]),
    ]);
    await waitFor(() => expect(screen.getByText("CSL")).toBeTruthy());
    expect(
      screen.getByText(
        /Above at every recorded close since Tue 24 Nov\. Last signalled at the Fri 20 Nov close/,
      ),
    ).toBeTruthy();
  });

  it("reads an earlier close as it stood, and says it is not the latest", async () => {
    const fetch = show(
      (url) =>
        url.includes("session=2026-11-25")
          ? [observed([row({ group: "signalled", book: { kind: "bought" } })], "2026-11-25")]
          : [observed([row()])],
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "Signalled at the last close 0" })).toBeTruthy());
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "2026-11-25" } });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Signalled at this close 1" })).toBeTruthy());
    expect(fetch.mock.calls.at(-1)![0]).toContain("/paper/opportunities?session=2026-11-25");
    expect(screen.getByText(/An earlier close: what the book held/)).toBeTruthy();
    expect(screen.getByText("book decided to buy")).toBeTruthy();
    fireEvent.click(screen.getByText("Go to the latest close"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Signalled at the last close 0" })).toBeTruthy());
  });

  it("says a close that was not recorded is missing", async () => {
    show(
      [
        {
          name: "swing-paper",
          mode: "paper",
          observed: false,
          sessions: ["2026-11-27"],
          note: "no reading is recorded for 2026-11-21. The recorded closes run from 2026-11-24 to 2026-11-27",
        },
      ],
      200,
      "/?session=2026-11-21",
    );
    await waitFor(() => expect(screen.getByText("That close is not recorded")).toBeTruthy());
    expect(screen.getByText(/No reading is recorded for 2026-11-21/)).toBeTruthy();
  });

  it("names the missing flag when no paper book is attached", async () => {
    show([], 501);
    await waitFor(() => expect(screen.getByText(/start the dashboard with --paper/)).toBeTruthy());
  });
});
