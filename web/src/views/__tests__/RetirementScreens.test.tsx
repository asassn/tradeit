import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RetirementDraw } from "@/components/Draw";
import { OtherHorizons } from "@/components/Horizons";
import type { AskIndex, DrawBook, DrawPick, RetirementDraws, RetirementReading } from "@/lib/api";
import { AskView } from "../AskView";
import { drawStatus } from "../StockContext";

/**
 * Retirement on the screens built for Swing. It picks at random four times a
 * year, so nothing here may suggest a stock is near being bought or was judged.
 */

const pick = (overrides: Partial<DrawPick> = {}): DrawPick => ({
  instrument_id: 1,
  ticker: "GAP",
  bought: true,
  quantity: 1306,
  reasons: [],
  standing: { kind: "held", since: "2026-12-15" },
  ...overrides,
});

const book = (overrides: Partial<DrawBook> = {}): DrawBook => ({
  name: "retirement-ladder-paper",
  title: "Retirement portfolio",
  role: "strategy",
  price_exits: true,
  last_session: "2026-12-15",
  sessions_behind: 0,
  next_draw: "2027-03-17",
  draws: 1,
  drawn_on: "2026-12-14",
  ...overrides,
});

const draws = (own: DrawPick[], other: DrawPick[], extra: Partial<DrawBook> = {}): RetirementDraws => ({
  rule: "Picks a random fifth.",
  caveat: "Random picks.",
  portfolios: [
    { ...book(extra), picks: own },
    { ...book({ name: "retirement-hold-paper", role: "yardstick", price_exits: false }), picks: other },
  ],
});

afterEach(() => vi.unstubAllGlobals());

const inRouter = (element: React.ReactNode, entry = "/") =>
  render(<MemoryRouter initialEntries={[entry]}>{element}</MemoryRouter>);

describe("the Retirement draw", () => {
  it("says how many were drawn and bought, and when it picks again", () => {
    const refused = pick({ instrument_id: 2, ticker: "AIG", bought: false, reasons: ["max_positions"], standing: null });
    inRouter(<RetirementDraw draws={draws([pick(), refused], [pick(), refused])} />);
    expect(screen.getByText(/drew 2 stocks at random and decided to buy 1 of them/)).toBeInTheDocument();
    expect(screen.getByText(/next draw is set for 17 Mar 2027/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Drawn and passed over 1" })).toBeInTheDocument();
    // Never "already holding the most positions": on its first draw it held none.
    expect(screen.getByText(/No places left: the stocks drawn ahead/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Bought 1" })).toBeInTheDocument();
  });

  it("sets a stock one portfolio has sold beside the yardstick still holding it", () => {
    // The stop-loss at work is the only thing this pair exists to show.
    const sold = pick({ standing: { kind: "sold", on: "2027-01-05" } });
    inRouter(<RetirementDraw draws={draws([sold], [pick()])} />);
    const line = within(screen.getByRole("link", { name: "GAP" }).closest("li")!);
    expect(line.getByText(/Sold on 5 Jan 2027/)).toBeInTheDocument();
    expect(line.getByText(/Holds it since 15 Dec 2026/)).toBeInTheDocument();
  });

  it("does not say an order is still to come once it has failed to fill", () => {
    const { unmount } = inRouter(
      <RetirementDraw draws={draws([pick({ standing: { kind: "waiting" } })], [])} />,
    );
    expect(screen.getByText(/Buys 1,306 shares at the next open/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /^Bought/ })).toBeNull();
    unmount();
    inRouter(<RetirementDraw draws={draws([pick({ standing: { kind: "unfilled" } })], [])} />);
    expect(screen.getByText(/never filled/)).toBeInTheDocument();
    expect(screen.queryByText(/at the next open/)).toBeNull();
  });

  it("says so before the first draw, rather than showing an empty list", () => {
    inRouter(<RetirementDraw draws={draws([], [], { drawn_on: null, next_draw: "2026-12-14" })} />);
    expect(screen.getByText(/Nothing has been drawn yet.*14 Dec 2026/)).toBeInTheDocument();
  });
});

describe("a stock's place in the draw", () => {
  const reading = (
    extra: Partial<RetirementReading>,
    own: Partial<RetirementReading["portfolios"][number]> = {},
  ): RetirementReading => ({
    rule: "",
    caveat: "",
    watched: true,
    portfolios: [{ ...book(), considered: 36, pick: null, ...own }],
    ...extra,
  });

  it("tells a stock that was not picked from one that never could be", () => {
    expect(drawStatus(reading({}))).toMatch(/^Not drawn: it was not among the 36/);
    expect(drawStatus(reading({ watched: false }))).toMatch(/^Cannot be drawn/);
    // Unknown is not "no": without Swing's list nothing says which it is.
    expect(drawStatus(reading({ watched: null }))).toMatch(/^Not drawn/);
    expect(drawStatus(reading({}, { pick: pick() }))).toMatch(/^Drawn: one of 36/);
  });
});

describe("the idle horizons", () => {
  it("names only what the server says is idle", () => {
    const { unmount } = render(<OtherHorizons idle={{ day: "Not running: no prices." }} />);
    expect(screen.getByText("Day")).toBeInTheDocument();
    expect(screen.queryByText("Retirement")).toBeNull();
    unmount();
    const { container } = render(<OtherHorizons idle={{}} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Ask, for another portfolio", () => {
  const index = (portfolio: string): AskIndex => ({
    available: true,
    caveat: "Quoted.",
    portfolio,
    portfolios: [
      { name: "swing-paper", title: "Swing portfolio" },
      { name: "retirement-ladder-paper", title: "Retirement portfolio" },
    ],
    stocks_are: portfolio === "swing-paper" ? "watched" : "drawn",
    sessions: ["2026-12-14"],
    questions: [
      { kind: "bought", session: "2026-12-14", instrument_id: 5, ticker: "ABT", text: "Why did it buy ABT?" },
    ],
    stocks: [{ instrument_id: 5, ticker: "ABT" }],
  });

  it("asks the portfolio that was picked, and keeps asking it", async () => {
    const fetch = vi.fn((url: string) => {
      const name = new URL(url, "http://x").searchParams.get("portfolio") ?? "swing-paper";
      const body = url.includes("/answer")
        ? { available: true, caveat: "", question: `From ${name}`, answer: [], unknown: [] }
        : index(name);
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response);
    });
    vi.stubGlobal("fetch", fetch);
    inRouter(<AskView />);
    await screen.findByRole("heading", { name: "From swing-paper" });
    fireEvent.click(screen.getByRole("button", { name: "Retirement" }));
    await screen.findByRole("heading", { name: "From retirement-ladder-paper" });

    fireEvent.click(screen.getByRole("button", { name: /Why did it buy ABT/ }));
    await waitFor(() =>
      expect(String(fetch.mock.calls.at(-1)![0])).toContain("portfolio=retirement-ladder-paper"),
    );
    expect(screen.getByRole("heading", { name: "From retirement-ladder-paper" })).toBeInTheDocument();
    expect(screen.getByText("Ask about any stock it has drawn")).toBeInTheDocument();
  });
});
