import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PaperBook, PaperPayload } from "@/lib/api";
import { PaperView } from "../PaperView";

/**
 * The home screen. What is tested is what it must not hide: a book with no
 * close recorded is not shown as zeros, a holding with no captured price is not
 * shown at cost, and the fact that refusals are not recorded is on screen.
 */

function book(overrides: Partial<PaperBook> = {}): PaperBook {
  return {
    name: "swing-paper",
    mode: "paper",
    initial_capital: 100000,
    inception_date: "2026-11-27",
    recorded: true,
    first_session: "2026-11-27",
    last_session: "2026-12-01",
    sessions_recorded: 3,
    cash: 90000,
    equity: 101000,
    peak_equity: 101500,
    drawdown_pct: 0.0049,
    return_since_inception: 0.01,
    position_count: 1,
    risk: { heat_pct: 0.012, gross_exposure_pct: 0.1, largest_position_pct: 0.1, limit_breaches: [] },
    equity_history: [
      { session: "2026-11-27", equity: 100000 },
      { session: "2026-11-30", equity: 101500 },
      { session: "2026-12-01", equity: 101000 },
    ],
    holdings: [
      {
        instrument_id: 7,
        reference: "AAA",
        quantity: 100,
        average_entry_price: 100,
        stop_price: 92,
        initial_stop_price: 92,
        opened_on: "2026-11-30",
        sessions_held: 2,
        highest_since_entry: 101,
        last_price: null,
        marked_on: null,
        market_value: null,
        unrealised: null,
        open_risk: null,
      },
    ],
    in_flight: [
      {
        client_order_id: "e-8-2026-12-01",
        instrument_id: 8,
        reference: "BBB",
        side: "buy",
        quantity: 10,
        filled_quantity: 0,
        status: "new",
        decided_on: "2026-12-01",
        intended_stop_price: 45,
      },
    ],
    recent_orders: [],
    closed: [],
    marks_from: null,
    names_from: "corpus",
    ...overrides,
  };
}

function show(portfolios: PaperBook[]) {
  const body: PaperPayload = {
    available: true,
    generated_at: "2026-12-01T03:20:00Z",
    portfolios,
    not_recorded: "What the book refused is not recorded yet.",
    headline_caveat: "Unproven strategy: this book shows the machinery works, not that it makes money.",
    caveats: ["Paper, not money."],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response)),
  );
  return render(
    <MemoryRouter>
      <PaperView />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

const CHANGES: NonNullable<PaperBook["since_last_close"]> = {
  available: true,
  session: "2026-12-01",
  previous_session: "2026-11-30",
  rule_since: "2026-11-30",
  decision_recorded: true,
  groups: [
    {
      key: "value",
      title: "Value",
      items: [{ group: "value", text: "Equity fell $500.00 (-0.49%).", source: "snapshots", instrument_id: null }],
    },
    { key: "filled", title: "Traded", items: [] },
    { key: "decided", title: "Decided for the next open", items: [] },
    { key: "refused", title: "Refused", items: [] },
    {
      key: "rule",
      title: "The rule read differently",
      items: ["A1", "A2", "A3", "A4", "A5", "A6", "A7"].map((t, n) => ({
        group: "rule" as const,
        text: `${t}: fell back below.`,
        source: "readings",
        instrument_id: n,
      })),
    },
  ],
  unknown: ["When each stop moved is not recorded."],
};

describe("PaperView", () => {
  it("shows Retirement apart from Swing, the yardstick named as one", async () => {
    show([
      book({ horizon: "swing", title: "Swing portfolio", role: "strategy" }),
      book({
        name: "retirement-ladder-paper",
        horizon: "retirement",
        title: "Retirement portfolio",
        role: "strategy",
        recorded: false,
        note: "no session recorded yet",
        about: "Every three months TradeIt picks a random fifth of the stocks it watches.",
        caveat: "Random picks, on purpose.",
      }),
      book({
        name: "retirement-hold-paper",
        horizon: "retirement",
        title: "Retirement yardstick",
        role: "yardstick",
        recorded: false,
        note: "no session recorded yet",
        caveat: "A yardstick, not a strategy.",
      }),
    ]);
    await waitFor(() => expect(screen.getByLabelText("Retirement, years")).toBeTruthy());
    const swing = screen.getByLabelText("Swing, days to weeks");
    const retirement = screen.getByLabelText("Retirement, years");
    expect(swing.textContent).toContain("Swing portfolio");
    expect(swing.textContent).not.toContain("Retirement");
    expect(retirement.textContent).toContain("Retirement portfolio");
    expect(retirement.textContent).toContain("Retirement yardstick");
    // Each book's own words, not the swing book's description of itself.
    expect(retirement.textContent).toContain("random fifth");
    expect(retirement.textContent).not.toContain("buy signal");
    expect(retirement.textContent).toContain("A yardstick, not a strategy.");
    expect(retirement.textContent).not.toContain("Unproven strategy");
  });

  it("never shows a stop for a portfolio that cannot sell on price", async () => {
    // The yardstick's record holds a stop for every purchase, used only to
    // size it. On screen it would read as a protection the portfolio lacks.
    const held = {
      name: "retirement-hold-paper",
      horizon: "retirement" as const,
      title: "Retirement yardstick",
      role: "yardstick" as const,
    };
    const first = show([book({ ...held, price_exits: true })]);
    await waitFor(() => expect(screen.getByText("At risk if every stop is hit")).toBeTruthy());
    expect(document.body.textContent).toMatch(/stop \$/);
    first.unmount();

    show([book({ ...held, price_exits: false })]);
    await waitFor(() => expect(screen.getByText("Stop-losses")).toBeTruthy());
    expect(screen.queryByText("At risk if every stop is hit")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Stop" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/stop \$/);
    expect(screen.getByText("The strategy and its evidence").getAttribute("href")).toBe(
      "/strategies?horizon=retirement",
    );
  });

  it("does not label a horizon when only one is shown", async () => {
    show([book({ horizon: "swing" })]);
    await waitFor(() => expect(screen.getByText(/^Unproven strategy/)).toBeTruthy());
    expect(screen.queryByText("Swing, days to weeks")).toBeNull();
  });

  it("says what changed since the close before, a quiet close included", async () => {
    show([book({ since_last_close: CHANGES })]);
    expect(await screen.findByText("Since the Mon 30 Nov close")).toBeTruthy();
    expect(screen.getByText(/Equity fell \$500/)).toBeTruthy();
    // Nothing traded and the decision is recorded: said, not left blank.
    expect(screen.getByText(/No trade, no order for the next open and no refusal/)).toBeTruthy();
    // Long groups fold: five shown, the rest one click away, none dropped.
    expect(screen.getByText("2 more")).toBeTruthy();
    expect(screen.getByText("A7: fell back below.")).toBeTruthy();
    expect(screen.getByText("When each stop moved is not recorded.")).toBeTruthy();
    // Sources are in Ask, linked, not on the morning read.
    expect(screen.queryByText(/^From /)).toBeNull();
    expect(screen.getByRole("link", { name: /With sources, in Ask/ }).getAttribute("href")).toBe(
      "/ask?changes=2026-12-01",
    );
  });

  it("does not claim a quiet close when the decision was not recorded", async () => {
    show([book({ since_last_close: { ...CHANGES, decision_recorded: false } })]);
    await screen.findByText("Since the Mon 30 Nov close");
    expect(screen.queryByText(/No trade, no order/)).toBeNull();
  });

  it("shows a book with no close recorded as such, not as zeros", async () => {
    const unrecorded: PaperBook = book({ recorded: false, note: "no session recorded yet" });
    delete unrecorded.equity;
    show([unrecorded]);
    await waitFor(() => expect(screen.getByText(/no session recorded yet/i)).toBeTruthy());
    expect(screen.queryByText("Equity")).toBeNull();
  });

  it("shows the holding, and a missing price as a dash rather than the entry", async () => {
    show([book()]);
    await waitFor(() => expect(screen.getAllByText(/AAA/).length).toBeGreaterThan(0));
    const row = screen.getAllByRole("row").find((r) => r.textContent?.startsWith("AAA"))!;
    const cells = Array.from(row.querySelectorAll("td")).map((td) => td.textContent);
    expect(cells[3]).toBe("—"); // Last
    expect(cells[2]).not.toBe("—"); // Entry is known
  });

  it("groups the holdings by broad sector, each with its own industry", async () => {
    show([
      book({
        industries: {
          available: true,
          as_of: "2026-12-01",
          divisions: [
            {
              division: "Manufacturing",
              share: 0.43,
              holdings: [
                {
                  instrument_id: 1,
                  reference: "AAA",
                  sic_code: 2834,
                  industry: "PHARMACEUTICAL PREPARATIONS",
                  share: 0.43,
                },
              ],
            },
            {
              division: null,
              share: null,
              holdings: [
                { instrument_id: 9, reference: "ZZZ", sic_code: null, industry: null, share: null },
              ],
            },
          ],
        },
      }),
    ]);
    expect(await screen.findByText("By industry")).toBeInTheDocument();
    expect(screen.getByText("Manufacturing")).toBeInTheDocument();
    expect(screen.getByText("43%")).toBeInTheDocument();
    expect(screen.getByText("Pharmaceutical preparations")).toBeInTheDocument();
    // No price, no share: a dash, never 0%.
    const shares = Array.from(document.querySelectorAll(".paper__sectorshare")).map(
      (e) => e.textContent,
    );
    expect(shares).toEqual(["43%", "—"]);
    expect(screen.getAllByText("No industry code on record").length).toBeGreaterThan(0);
  });

  it("lists the order waiting to fill, with its decided stop", async () => {
    show([book()]);
    await waitFor(() => expect(screen.getByText("BBB")).toBeTruthy());
    expect(screen.getByRole("heading", { name: /At the next open 1/ })).toBeTruthy();
    expect(screen.getByText("will buy")).toBeTruthy();
    expect(screen.getByText(/stop \$45/)).toBeTruthy();
  });

  it("says refusals were not recorded for a book written before they were", async () => {
    show([book({ refusals_recorded: false })]);
    await waitFor(() => expect(screen.getByText(/Not recorded: what the book refused/)).toBeTruthy());
    expect(screen.queryByText(/Nothing refused/)).toBeNull();
  });

  it("groups refusals by reason in words, keeping every reason and the stage", async () => {
    // The invariant the old per-row layout held: no reason a refusal hit is
    // dropped, and the stage that refused it is still on the page. Grouped
    // now, so two names refused for the same reason share one line.
    show([
      book({
        refusals_recorded: true,
        decisions: [
          { session: "2026-12-01", summary: "3 considered, 1 entered, 0 exit(s), 2 declined", declined: 2, undecided: null },
        ],
        refused: [
          {
            session: "2026-12-01",
            instrument_id: 9,
            reference: "CCC",
            stage: "risk",
            reasons: ["portfolio_heat", "max_positions"],
            detail: "portfolio_heat: over 6%",
          },
          {
            session: "2026-12-01",
            instrument_id: 10,
            reference: "DDD",
            stage: "risk",
            reasons: ["portfolio_heat", "max_positions"],
            detail: "max_positions: 12 open",
          },
          {
            session: "2026-12-01",
            instrument_id: 11,
            reference: "EEE",
            stage: "sizing",
            reasons: ["portfolio_heat_budget"],
            detail: "sizer: portfolio_heat_budget allows 0.0000 shares",
          },
        ],
      }),
    ]);
    await waitFor(() => expect(screen.getByRole("heading", { name: /Refused at the last close 3/ })).toBeTruthy());
    const both = screen.getByText(
      "Total risk across holdings is at its limit; Already holding the most positions allowed",
    );
    expect(both).toBeTruthy();
    expect(screen.getByText("CCC, DDD")).toBeTruthy();
    expect(screen.getByText(/Risk budget used up/)).toBeTruthy();
    expect(screen.getByText(/CCC, 2026-12-01, risk: portfolio_heat: over 6%/)).toBeTruthy();
    expect(screen.getByText(/EEE, 2026-12-01, sizing/)).toBeTruthy();
    expect(screen.queryByText(/Not recorded: what the book refused/)).toBeNull();
  });

  it("shows a closed trade's result only from recorded fills", async () => {
    const trade = {
      instrument_id: 7,
      reference: "AAA",
      opened_on: "2026-11-27",
      closed_on: "2026-12-01",
      quantity: 10,
      average_entry_price: 100,
      sessions_held: 2,
      exit_price: 110,
      gross_pnl: 100,
      costs: 2,
      net_pnl: 98,
      return_pct: 0.1,
    };
    show([
      book({
        results_recorded: true,
        closed: [trade],
        closed_count: 1,
        closed_summary: { closed: 1, with_result: 1, won: 1, gross_pnl: 100, net_pnl: 98 },
      }),
    ]);
    await waitFor(() => expect(screen.getByRole("heading", { name: /Closed 1/ })).toBeTruthy());
    expect(screen.getByText("$110.00")).toBeTruthy();
    expect(screen.getByText("+10.0%")).toBeTruthy();
    expect(screen.getByText(/1 made money/)).toBeTruthy();
  });

  it("says results were not recorded rather than showing zeros", async () => {
    show([
      book({
        results_recorded: false,
        closed: [
          {
            instrument_id: 7,
            reference: "AAA",
            opened_on: "2026-11-27",
            closed_on: "2026-12-01",
            quantity: 10,
            average_entry_price: 100,
            sessions_held: 2,
            exit_price: null,
            gross_pnl: null,
            costs: null,
            net_pnl: null,
            return_pct: null,
          },
        ],
      }),
    ]);
    await waitFor(() => expect(screen.getByText(/Results not recorded/)).toBeTruthy());
    expect(screen.queryByText("$0.00")).toBeNull();
  });

  it("says nothing was refused only when the sessions were recorded", async () => {
    show([
      book({
        refusals_recorded: true,
        decisions: [
          { session: "2026-12-01", summary: "0 considered, 0 entered, 0 exit(s), 0 declined", declined: 0, undecided: null },
        ],
        refused: [],
      }),
    ]);
    await waitFor(() =>
      expect(screen.getByText(/Nothing refused at the 2026-12-01 close\./)).toBeTruthy(),
    );
  });

  it("sets the return beside holding every stock, and says why when it cannot", async () => {
    show([
      book({
        return_since_first_session: 0.01,
        benchmark: {
          available: true,
          note: "2 stocks bought in equal amounts",
          stocks: 2,
          from_session: "2026-11-27",
          return: 0.05,
          history: [
            { session: "2026-11-27", level: 1 },
            { session: "2026-11-30", level: 1.02 },
            { session: "2026-12-01", level: 1.05 },
          ],
        },
      }),
    ]);
    // Since 2026-12-08 the comparison is the scorecard's second row, beside
    // the book's own, rather than a tile of its own. Read from that row: the
    // chart's axis also names its top, +5.0%.
    await waitFor(() => expect(screen.getByText(/^Holding every stock instead/)).toBeTruthy());
    const row = screen.getByText(/^Holding every stock instead/).closest("tr");
    expect(row?.textContent).toContain("+5.0%");
    expect(row?.textContent).toContain("2 stocks, equal amounts");
    const own = screen.getByText("This portfolio").closest("tr");
    expect(own?.textContent).toContain("+1.0%");
    // The bars share one scale per measure, so their lengths compare: +1%
    // beside +5% is a fifth as long, both to the right of the zero mark.
    const ownBar = own!.querySelector<HTMLElement>(".score__fill")!;
    const heldBar = row!.querySelector<HTMLElement>(".score__fill")!;
    expect(heldBar.style.width).toBe("50%");
    expect(ownBar.style.width).toBe("10%");
    expect(ownBar.style.left).toBe("50%");
  });

  it("gives the equity chart its dates and names the worst fall", async () => {
    // 100,000 -> 101,500 -> 101,000: the fall is from the 30th's high.
    show([book()]);
    await waitFor(() =>
      expect(screen.getByText(/Worst fall -0\.5%, 2026-11-30 to 2026-12-01/)).toBeTruthy(),
    );
    const chart = screen.getByRole("img");
    expect(chart.getAttribute("aria-label")).toMatch(/worst fall -0\.5%/);
    // The first and last sessions label the time axis.
    expect(screen.getAllByText("2026-11-27").length).toBeGreaterThan(0);
    expect(screen.getAllByText("2026-12-01").length).toBeGreaterThan(0);
  });

  it("says when the book never fell below an earlier high", async () => {
    show([
      book({
        equity_history: [
          { session: "2026-11-27", equity: 100000 },
          { session: "2026-11-30", equity: 101500 },
        ],
      }),
    ]);
    await waitFor(() => expect(screen.getByText("Never below a previous high")).toBeTruthy());
  });

  it("shows no comparison number when none could be computed", async () => {
    show([book({ benchmark: { available: false, note: "no forward record attached" } })]);
    await waitFor(() => expect(screen.getByText("Holding every stock instead")).toBeTruthy());
    expect(screen.getAllByText(/no forward record attached/).length).toBeGreaterThan(0);
  });

  it("puts the unproven caveat at the top, not only in the footer", async () => {
    show([book()]);
    await waitFor(() => expect(screen.getByText(/^Unproven strategy/)).toBeTruthy());
    const caveat = screen.getByText(/^Unproven strategy/);
    expect(caveat.closest("details")).toBeNull();
  });

  it("says when the book is not current, and names the missed session", async () => {
    show([book({ sessions_behind: 1, missed_sessions: ["2026-12-02"] })]);
    await waitFor(() => expect(screen.getByText(/Not current/)).toBeTruthy());
    expect(screen.getByText(/2026-12-02/)).toBeTruthy();
    expect(screen.getByText("1 trading day old")).toBeTruthy();
  });

  it("names the failure when the book is not attached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: false,
          status: 501,
          json: () => Promise.resolve({ detail: "no paper book is attached" }),
        } as Response),
      ),
    );
    render(
      <MemoryRouter>
        <PaperView />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByText(/no paper book is attached/)).toBeTruthy());
  });
});
