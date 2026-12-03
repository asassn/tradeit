import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AskAnswer, AskIndex } from "@/lib/api";
import { AskView, sessionDay } from "../AskView";

const INDEX: AskIndex = {
  available: true,
  caveat: "These are the book's own records, quoted.",
  portfolio: "swing-paper",
  sessions: ["2026-11-27", "2026-11-26"],
  latest: "2026-11-27",
  questions: [
    {
      kind: "sold",
      session: "2026-11-27",
      instrument_id: 7,
      ticker: "B",
      text: "Why did it sell B?",
    },
    {
      kind: "bought",
      session: "2026-11-26",
      instrument_id: 9,
      ticker: "CSL",
      text: "Why did it buy CSL?",
    },
  ],
  stocks: [
    { instrument_id: 1, ticker: "AAPL" },
    { instrument_id: 9, ticker: "CSL" },
  ],
};

function answer(question: string, overrides: Partial<AskAnswer> = {}): AskAnswer {
  return {
    available: true,
    caveat: "",
    question,
    answer: [{ text: `Answer to: ${question}`, source: "journal entry 12" }],
    unknown: [],
    ...overrides,
  };
}

function serve(index: AskIndex, answers: (url: string) => AskAnswer) {
  const fetch = vi.fn((url: string) =>
    Promise.resolve({
      ok: true,
      json: () => Promise.resolve(url.includes("/paper/ask/answer") ? answers(url) : index),
    } as Response),
  );
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter>
      <AskView />
    </MemoryRouter>,
  );
  return fetch;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AskView: what changed", () => {
  it("answers what changed at a close, with the row behind every line", async () => {
    const index: AskIndex = {
      ...INDEX,
      changes: [
        {
          kind: "changed",
          session: "2026-11-27",
          instrument_id: null,
          ticker: null,
          text: "What changed at the Fri 27 Nov 2026 close?",
        },
      ],
    };
    const fetch = vi.fn((url: string) =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve(
            url.includes("/paper/changes")
              ? {
                  available: true,
                  session: "2026-11-27",
                  previous_session: "2026-11-26",
                  decision_recorded: true,
                  groups: [
                    {
                      key: "filled",
                      title: "Traded",
                      items: [{ group: "filled", text: "B: sold 10 shares.", source: "fill 3, order 2", instrument_id: 7 }],
                    },
                  ],
                  unknown: ["When each stop moved is not recorded."],
                }
              : url.includes("/paper/ask/answer")
                ? answer("Why did it sell B?")
                : index,
          ),
      } as Response),
    );
    vi.stubGlobal("fetch", fetch);
    render(
      <MemoryRouter>
        <AskView />
      </MemoryRouter>,
    );
    await screen.findByRole("heading", { name: /Why did it sell B/ });
    fireEvent.click(screen.getByRole("button", { name: /What changed at the Fri 27 Nov 2026 close/ }));
    expect(
      await screen.findByRole("heading", {
        // The weekday's comma depends on the runtime's locale data.
        name: /What changed at the Fri,? 27 Nov 2026 close, against Thu,? 26 Nov 2026/,
      }),
    ).toBeTruthy();
    expect(screen.getByText("B: sold 10 shares.")).toBeTruthy();
    expect(screen.getByText("From fill 3, order 2")).toBeTruthy();
    expect(screen.getByText("When each stop moved is not recorded.")).toBeTruthy();
    // The act questions no longer read as the one being answered.
    expect(screen.getByRole("button", { name: /Why did it sell B/ }).getAttribute("aria-pressed")).toBe("false");
    expect(fetch.mock.calls.some(([u]) => String(u).includes("/paper/changes?session=2026-11-27"))).toBe(true);
  });
});

describe("AskView", () => {
  it("opens on the newest thing the book did, every sentence with its source", async () => {
    const fetch = serve(INDEX, () =>
      answer("Why did it sell B at the 2026-11-27 close?", {
        unknown: ["Why it sold is not recorded."],
      }),
    );
    expect(await screen.findByRole("heading", { name: /Why did it sell B/ })).toBeTruthy();
    expect(screen.getByText("From journal entry 12")).toBeTruthy();
    expect(screen.getByText("What the record does not say")).toBeTruthy();
    expect(screen.getByText("Why it sold is not recorded.")).toBeTruthy();
    expect(fetch.mock.calls.some(([u]) => String(u).includes("session=2026-11-27&instrument=7"))).toBe(
      true,
    );
  });

  it("answers the question picked from the list", async () => {
    const fetch = serve(INDEX, (url) =>
      answer(url.includes("instrument=9") ? "Why did it buy CSL?" : "Why did it sell B?"),
    );
    await screen.findByRole("heading", { name: /Why did it sell B/ });
    fireEvent.click(screen.getByRole("button", { name: /Why did it buy CSL/ }));
    expect(await screen.findByRole("heading", { name: "Why did it buy CSL?" })).toBeTruthy();
    expect(fetch.mock.calls.some(([u]) => String(u).includes("session=2026-11-26&instrument=9"))).toBe(
      true,
    );
  });

  it("asks about any watched stock, and refuses one it does not watch", async () => {
    const fetch = serve(INDEX, (url) =>
      answer(url.includes("instrument=1") ? "What did the book do with AAPL?" : "Why did it sell B?"),
    );
    await screen.findByRole("heading", { name: /Why did it sell B/ });
    const box = screen.getByRole("combobox", { name: /Stock/ });

    fireEvent.change(box, { target: { value: "ZZZZ" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(screen.getByRole("alert").textContent).toMatch(/not among the 2 stocks/);

    fireEvent.change(box, { target: { value: "aapl" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("heading", { name: /AAPL/ })).toBeTruthy();
    expect(fetch.mock.calls.some(([u]) => String(u).includes("instrument=1"))).toBe(true);
  });

  it("says a book with no recorded session has nothing to explain", async () => {
    serve({ ...INDEX, sessions: [], questions: [], stocks: [], latest: null }, () => answer("x"));
    await waitFor(() => expect(screen.getByText(/no recorded session yet/)).toBeTruthy());
  });

  it("reads a session as a calendar day, whatever the time zone", () => {
    expect(sessionDay("2026-11-27")).toMatch(/27/);
    expect(sessionDay("2026-11-27")).toMatch(/2026/);
  });
});
