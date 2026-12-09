import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { idleReason, withoutRefs } from "@/lib/plain";
import { StocksHome } from "../StocksHome";

/**
 * Stocks before one is chosen (2026-12-08). Until then the page was database
 * counts and "Press ⌘K", with nothing to click; these hold that it now offers
 * a way in from each of the three places a reader comes from.
 */

const PAPER = {
  available: true,
  portfolios: [
    {
      name: "swing-paper",
      holdings: [{ instrument_id: 2569, reference: "CSL", opened_on: "2026-11-30" }],
    },
  ],
};

const OPPS = {
  available: true,
  portfolios: [
    {
      name: "swing-paper",
      observed: true,
      rows: [
        { instrument_id: 1, ticker: "FAR", group: "below", gap: -0.09 },
        { instrument_id: 2, ticker: "NEAR", group: "below", gap: -0.001 },
        { instrument_id: 3, ticker: "UP", group: "above", gap: 0.05 },
        { instrument_id: 4, ticker: "SIG", group: "signalled", gap: 0.002 },
      ],
    },
  ],
};

function stub() {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      const body = url.includes("/securities/search")
        ? { query: "carl", results: [{ security_id: 2569, ticker: "CSL", name: "CARLISLE COMPANIES INC", is_current: true, first_day: null, last_day: null }] }
        : url.includes("/paper/opportunities")
          ? OPPS
          : PAPER;
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) } as Response);
    }),
  );
  render(
    <MemoryRouter>
      <StocksHome />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StocksHome", () => {
  it("links the stocks the portfolio holds", async () => {
    stub();
    await waitFor(() => expect(screen.getByText("CSL")).toBeTruthy());
    expect(screen.getByText("CSL").closest("a")?.getAttribute("href")).toBe("/securities/2569");
  });

  it("lists the stocks nearest a buy signal, a signal first, and not those already above", async () => {
    stub();
    await waitFor(() => expect(screen.getByText("NEAR")).toBeTruthy());
    const order = ["SIG", "NEAR", "FAR"].map((t) =>
      screen.getByText(t).compareDocumentPosition(screen.getByText("FAR")),
    );
    expect(order[0]! & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText("UP")).toBeNull();
  });

  it("searches as you type and links each match", async () => {
    stub();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "carl" } });
    await waitFor(() => expect(screen.getByText("CARLISLE COMPANIES INC")).toBeTruthy());
    expect(screen.getByRole("heading", { name: "Matches 1" })).toBeTruthy();
  });
});

describe("plain text from the record", () => {
  it("drops a decision record's number and nothing else", () => {
    expect(withoutRefs("beat simply holding the stocks (ADR-0040). This shows.")).toBe(
      "beat simply holding the stocks. This shows.",
    );
    expect(withoutRefs("no reference here.")).toBe("no reference here.");
  });

  it("gives an idle horizon's reason without repeating that it is idle", () => {
    expect(idleReason("Not running: it needs intraday prices (ADR-0030).")).toBe(
      "It needs intraday prices.",
    );
  });
});
