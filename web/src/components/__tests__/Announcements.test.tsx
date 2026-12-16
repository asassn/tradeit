import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Announcement, BookAnnouncements, StockAnnouncements } from "@/lib/api";
import { marketTime } from "@/lib/dates";
import { BookNews, StockNews } from "../Announcements";

const NOTE = "Read from the companies' own filings. No portfolio buys or sells on it.";

const item = (overrides: Partial<Announcement> = {}): Announcement => ({
  instrument_id: 1062,
  says: ["A change among directors or top executives, or in their pay"],
  amends: false,
  form_type: "8-K",
  items: "5.02",
  public_at: "2026-12-09T12:30:30+00:00",
  time_estimated: false,
  url: "https://www.sec.gov/Archives/edgar/data/21076/000120677426000630/clx.htm",
  ...overrides,
});

const book = (overrides: object = {}): BookAnnouncements => ({
  available: true,
  days: 7,
  stocks: 10,
  answered: 10,
  checked_at: "2026-12-16T03:15:00+00:00",
  unchecked: [],
  items: [{ ...item(), reference: "CLX" }],
  note: NOTE,
  ...overrides,
});

const show = (news: BookAnnouncements | undefined) =>
  render(
    <MemoryRouter>
      <BookNews news={news} />
    </MemoryRouter>,
  );

function stock(answer: StockAnnouncements) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(answer) } as Response),
    ),
  );
  render(
    <MemoryRouter>
      <StockNews securityId="1062" />
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("the market's own time", () => {
  it("is Eastern wherever the reader is", () => {
    expect(marketTime("2026-12-09T12:30:30+00:00")).toBe("Wed 9 Dec, 7:30 am ET");
    // Beside a check made this year, last year's December says so.
    expect(marketTime("2025-12-17T12:30:30+00:00", "day", "2026-12-16T03:15:00+00:00")).toBe("Wed, 17 Dec 2025");
    // Still the evening of the 15th in New York.
    expect(marketTime("2026-12-16T03:15:00+00:00")).toBe("Tue 15 Dec, 10:15 pm ET");
  });
});

describe("news on Today", () => {
  it("names the stock, the kind of event, when, and the company's document", () => {
    show(book());
    expect(screen.getByRole("link", { name: "CLX" })).toHaveAttribute("href", "/securities/1062");
    expect(screen.getByText(/A change among directors or top executives/)).toBeInTheDocument();
    expect(screen.getByText("Wed 9 Dec, 7:30 am ET")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /CLX's report of .* at sec.gov/ })).toHaveAttribute(
      "href",
      item().url,
    );
    expect(screen.getByText(/No portfolio buys or sells on it/)).toBeInTheDocument();
  });

  it("gives a day and no time when only the day is known", () => {
    show(book({ items: [{ ...item({ time_estimated: true }), reference: "CLX" }] }));
    expect(screen.getByText("Wed 9 Dec")).toBeInTheDocument();
  });

  it("says a quiet week is quiet, of how many stocks", () => {
    show(book({ items: [] }));
    expect(screen.getByText(/None of the 10 stocks .* has reported a major event/)).toBeInTheDocument();
  });

  it("does not call a stock quiet when the SEC did not answer", () => {
    show(book({ items: [], answered: 0, stocks: 2, unchecked: ["CLX", "GD"] }));
    expect(screen.queryByText(/has reported a major event/)).toBeNull();
    expect(screen.getByText(/Not known for CLX and GD/)).toBeInTheDocument();
  });

  it("is absent when nothing is held, and when the service is older than it", () => {
    const { container } = show(book({ stocks: 0, items: [] }));
    expect(container).toBeEmptyDOMElement();
    expect(show(undefined).container).toBeEmptyDOMElement();
  });

  it("folds a long week away rather than pushing the holdings down", () => {
    const items = Array.from({ length: 6 }, (_, n) => ({
      ...item({ url: `https://www.sec.gov/${n}`, instrument_id: n }),
      reference: `S${n}`,
    }));
    show(book({ items }));
    expect(screen.queryByText("S5")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 2 more" }));
    expect(screen.getByText("S5")).toBeInTheDocument();
  });
});

describe("news on a stock's page", () => {
  const watched = {
    available: true,
    watched: true,
    answered: true,
    checked_at: "2026-12-16T03:15:00+00:00",
    covers_from: "2025-12-16",
    note: NOTE,
  } as const;

  it("says what else a filing reports, and that it corrects an earlier one", async () => {
    const says = ["Financial results", "Information shared with investors"];
    stock({ ...watched, items: [item({ says, amends: true })] });
    expect(await screen.findByText(/Financial results \(correcting an earlier report\)/)).toBeInTheDocument();
    expect(screen.getByText("Also: information shared with investors.")).toBeInTheDocument();
    expect(screen.getByText(/since 16 Dec 2025/)).toBeInTheDocument();
  });

  it("says a stock is not followed rather than showing it as quiet", async () => {
    stock({ available: true, watched: false, watched_stocks: 195, items: [], note: NOTE });
    expect(await screen.findByText(/Not followed.*195 stocks/)).toBeInTheDocument();
  });

  it("warns that newer news may be missing when the checks have stopped", async () => {
    stock({ ...watched, answered: false, items: [item()] });
    expect(await screen.findByText(/anything newer is missing/)).toBeInTheDocument();
  });

  it("says why when nothing has been asked yet", async () => {
    stock({ available: false, note: "The nightly run has not asked the SEC yet." });
    expect(await screen.findByText(/has not asked the SEC yet/)).toBeInTheDocument();
  });
});
