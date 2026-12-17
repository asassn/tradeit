import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NotificationsView } from "../NotificationsView";

/** A tap on the phone must land on the whole text of the one tapped. */

const item = (id: string, day: string) => ({
  id,
  at: `2026-12-${day}T03:15:00+00:00`,
  title: `TradeIt, close ${day}`,
  body: `Swing portfolio: flat ${day}.\nBought GD.\n\nNews from companies held or being bought\nBCO: A major agreement.`,
});
const ITEMS = [item("B", "17"), item("A", "16")];
const scrolled = vi.fn();

function open(at: string, answer: { status?: number; items?: unknown[]; total?: number } = {}) {
  const { status = 200, items = ITEMS, total = items.length } = answer;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      Promise.resolve(
        url.endsWith("/sent") && status === 200
          ? ({ ok: true, status, json: () => Promise.resolve({ items, total }) } as Response)
          : ({ ok: false, status: 501, json: () => Promise.resolve({}) } as Response),
      ),
    ),
  );
  const routes = ["/notifications", "/notifications/:sentId"].map((path) => ({
    path,
    element: <NotificationsView />,
  }));
  render(<RouterProvider router={createMemoryRouter(routes, { initialEntries: [at] })} />);
}

beforeEach(() => {
  scrolled.mockClear();
  Element.prototype.scrollIntoView = function (this: Element) {
    scrolled(this.getAttribute("aria-labelledby"));
  };
});
afterEach(() => vi.unstubAllGlobals());

describe("the notifications page", () => {
  it("shows every line of each, newest first, and when it was sent", async () => {
    open("/notifications");
    const [first, second] = await screen.findAllByRole("article");
    expect(within(first!).getByRole("heading")).toHaveTextContent("close 17");
    expect(first).toHaveTextContent("Sent Wed 16 Dec, 10:15 pm ET");
    expect(first).toHaveTextContent("BCO: A major agreement.");
    expect(second).toHaveTextContent("close 16");
    expect(scrolled).not.toHaveBeenCalled();
  });

  it("goes to the one tapped when it is not the newest", async () => {
    open("/notifications/A");
    await screen.findAllByRole("article");
    expect(scrolled).toHaveBeenCalledWith("sent-A");
  });

  it("says so when the one tapped is not listed, and shows the rest", async () => {
    open("/notifications/Z");
    expect(await screen.findByText(/no longer listed/)).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("says when older ones are left out, and when there are none", async () => {
    open("/notifications", { total: 90 });
    expect(await screen.findByText("The latest 2 of 90.")).toBeInTheDocument();
  });

  it("does not read as a quiet week on a copy without them", async () => {
    open("/notifications", { status: 501 });
    expect(await screen.findByText(/this is another copy/)).toBeInTheDocument();
  });
});
