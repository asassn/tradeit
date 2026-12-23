import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { industryName } from "@/lib/plain";
import { IndustryTab } from "../IndustryTab";

/**
 * The industry tab says where a stock stands among its peers and what a
 * higher figure means, and never which end is better (ADR-0036).
 */

const row = (id: number, ticker: string, extra: Record<string, number | null> = {}) => ({
  security_id: id,
  ticker,
  name: `${ticker} INC`,
  sic_code: 2834,
  change_3m: 0.05,
  change_12m: 0.1,
  revenue_growth: 0.04,
  fcf_yield: 0.03,
  price_to_earnings: 20,
  price_to_book: 3,
  market_cap: 5e9,
  ...extra,
});

const measure = (
  key: string,
  label: string,
  higher: string,
  value: number | null,
  position: { below: number; above: number; level: number } | null,
  n = 6,
) => ({
  key,
  label,
  higher_means: higher,
  value,
  peers_with_value: n,
  median: 0.1,
  position,
});

const BODY = {
  security_id: 1,
  available: true,
  as_of: "2026-09-04",
  built_at: "2026-12-22T02:30:00+00:00",
  source: { list: "SEC list", url: "https://www.sec.gov/x", retrieved: "2026-12-21" },
  stock: row(1, "AAA", { price_to_earnings: null }),
  industry: { code: 2834, title: "PHARMACEUTICAL PREPARATIONS", division: "Manufacturing", observed_on: "2025-03-01" },
  group: {
    digits: 4,
    label: "PHARMACEUTICAL PREPARATIONS",
    widened: false,
    thin: false,
    companies: 6,
    codes: [{ code: 2834, title: "PHARMACEUTICAL PREPARATIONS", companies: 6 }],
  },
  measures: [
    measure("change_12m", "Price change, 12 months", "rose more", 0.3, { below: 4, above: 2, level: 0 }),
    measure("price_to_earnings", "Price to earnings", "more expensive on earnings", null, null, 2),
    measure("market_cap", "Market value", "larger", 5e9, { below: 2, above: 2, level: 2 }),
  ],
  peers: [row(2, "BBB"), row(3, "CCC")],
  caveats: ["As of 2026-09-04, the last day the corpus holds prices for every stock."],
};

function open(body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) } as Response),
    ),
  );
  const router = createMemoryRouter(
    [{ path: "/securities/:securityId", element: <IndustryTab securityId="1" /> }],
    { initialEntries: ["/securities/1"] },
  );
  render(<RouterProvider router={router} />);
}

afterEach(() => vi.unstubAllGlobals());

describe("the industry tab", () => {
  it("names the industry in words and says how many it is compared with", async () => {
    open(BODY);
    expect(await screen.findByText("Pharmaceutical preparations")).toBeInTheDocument();
    expect(screen.getByText(/the 6 other companies the SEC classes under the same code/)).toBeInTheDocument();
    expect(screen.getByText(/Prices as of 4 Sept? 2026/)).toBeInTheDocument();
  });

  it("says where the stock stands and what higher means, ties included", async () => {
    open(BODY);
    expect(await screen.findByText("Rose more than 4 of 6.")).toBeInTheDocument();
    expect(screen.getByText("Larger than 2 of 6, level with 2.")).toBeInTheDocument();
  });

  it("shows a refused figure as absent, never as zero", async () => {
    open(BODY);
    expect(
      await screen.findByText("Not available for this company. 2 in the group have it."),
    ).toBeInTheDocument();
  });

  it("explains a group widened beyond the exact code", async () => {
    open({
      ...BODY,
      group: {
        ...BODY.group,
        digits: 3,
        label: "SIC codes 2830 to 2839",
        widened: true,
        codes: [
          { code: 2834, title: "PHARMACEUTICAL PREPARATIONS", companies: 2 },
          { code: 2836, title: "BIOLOGICAL PRODUCTS, (NO DIAGNOSTIC SUBSTANCES)", companies: 4 },
        ],
      },
    });
    expect(await screen.findByText(/Too few companies share its exact code/)).toBeInTheDocument();
    expect(screen.getByText(/Biological products/)).toBeInTheDocument();
  });

  it("draws no verdict", async () => {
    open(BODY);
    await screen.findByText("Pharmaceutical preparations");
    const text = document.body.textContent ?? "";
    for (const word of ["undervalued", "overvalued", "buy", "sell", "better", "worse"]) {
      expect(text.toLowerCase()).not.toMatch(new RegExp(`\\b${word}\\b`));
    }
  });

  it("says once why a company's share-based figures are blank", async () => {
    const why = "It is incorporated in the United Kingdom, as its 10-Q of 19 May 2026 records.";
    open({ ...BODY, share_count_doubt: why });
    expect(await screen.findByText("Market value and figures per share left out")).toBeInTheDocument();
    expect(screen.getAllByText(new RegExp(why.slice(0, 40)))).toHaveLength(1);
  });

  it("shows no such note for a company whose share count is used", async () => {
    open({ ...BODY, share_count_doubt: null });
    await screen.findByText("Pharmaceutical preparations");
    expect(screen.queryByText("Market value and figures per share left out")).toBeNull();
  });

  it("says how its shares were counted when a cover settled it", async () => {
    const note = "It trades here as depositary shares, each standing for 4 of the company's own shares.";
    open({ ...BODY, share_count_doubt: null, share_count_note: note });
    expect(await screen.findByText("How its shares are counted")).toBeInTheDocument();
    expect(screen.getByText(note)).toBeInTheDocument();
  });

  it("says plainly when the stock was not trading on the day", async () => {
    open({ security_id: 1, available: false, note: "this stock did not trade on 2026-09-04" });
    expect(await screen.findByText(/did not trade on 2026-09-04/)).toBeInTheDocument();
  });
});

describe("industry names", () => {
  it("sets the SEC's capitals in sentence case and keeps its abbreviation", () => {
    expect(industryName("SERVICES-PREPACKAGED SOFTWARE")).toBe("Services-prepackaged software");
    expect(industryName("SERVICES-SERVICES, NEC")).toBe("Services-services, NEC");
  });

  it("never invents a name for a code off the list", () => {
    expect(industryName(null, 1044)).toBe("SEC code 1044");
    expect(industryName(null)).toBe("No industry code on record");
  });
});
