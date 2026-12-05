import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DraftCheck, StrategiesPayload } from "@/lib/api";
import { StrategyEditView } from "../StrategyEditView";
import { storedVersion } from "./strategyFixtures";

const PARENT = storedVersion();

function payload(writable: boolean): StrategiesPayload {
  return {
    available: true,
    strategies: [],
    unserved: {},
    not_built: [],
    store: { attached: true, writable, problems: [] },
    versions: { ma_cross_baseline: [PARENT] },
    trial_cost: {
      available: true,
      recorded: 146,
      next_trial: 147,
      hurdle_now: 2.661,
      hurdle_next: 2.6633,
      source: "x",
    },
    not_composable: ["Going short with this rule: the crossover rule only enters long."],
  };
}

const changed: DraftCheck = {
  ok: true,
  problems: [],
  digest: "aaaa1111bbbb",
  summary: "Buys when a stock's 20-day average price crosses above its 200-day average.",
  differs: ["Short average"],
  existing: null,
  first_gate: { passes: true, findings: [] },
};

function show(writable: boolean, check: DraftCheck = changed, from = PARENT.digest) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, body });
      const reply = url.endsWith("/strategies/check")
        ? check
        : url.endsWith("/strategies/drafts")
          ? { created: true, version: storedVersion({ version: 3, digest: "aaaa1111bbbb", state_label: "Draft" }) }
          : payload(writable);
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(reply) } as Response);
    }),
  );
  render(
    <MemoryRouter initialEntries={[`/strategies/new?from=${from}`]}>
      <StrategyEditView />
    </MemoryRouter>,
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StrategyEditView", () => {
  it("offers only what can run, shows the rest as fixed or not composable", async () => {
    show(true);
    await waitFor(() => expect(screen.getByText("Short average, in days")).toBeTruthy());
    expect(screen.getAllByRole("textbox")).toHaveLength(4); // three numbers and the note
    expect(screen.getByText("Not changed here")).toBeTruthy();
    expect(screen.getByText(/crossover rule only enters long/)).toBeTruthy();
    expect(screen.getByText("trial 147")).toBeTruthy();
  });

  it("checks as you type, then saves a new draft with its reason", async () => {
    const calls = show(true);
    const fast = await screen.findByDisplayValue("50");
    fireEvent.change(fast, { target: { value: "20" } });
    await waitFor(() => expect(screen.getByText("Short average: 50 days → 20 days")).toBeTruthy());
    const save = screen.getByRole("button", { name: "Save as a new draft" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // no reason given yet
    fireEvent.change(screen.getByPlaceholderText(/One or two sentences/), {
      target: { value: "A faster signal." },
    });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(screen.getByText("Saved as version 3")).toBeTruthy());
    const sent = calls.find((c) => c.url.endsWith("/strategies/drafts"))!.body;
    expect(sent).toEqual({
      parent: PARENT.digest,
      fast: 20,
      slow: 200,
      stop_pct: "0.08",
      note: "A faster signal.",
    });
    expect(screen.getByText(/nothing has been committed, and nothing has been tested/)).toBeTruthy();
  });

  it("will not save a version that already exists", async () => {
    show(true, { ...changed, differs: [], existing: { version: 2, digest: PARENT.digest } });
    await waitFor(() => expect(screen.getByText("already exists")).toBeTruthy());
    fireEvent.change(screen.getByPlaceholderText(/One or two sentences/), { target: { value: "x" } });
    expect((screen.getByRole("button", { name: "Save as a new draft" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says why saving is off, and still checks", async () => {
    show(false, { ok: false, problems: ["The long average must cover more days than the short one."] });
    await waitFor(() => expect(screen.getByText(/Saving is off/)).toBeTruthy());
    expect((await screen.findByRole("alert")).textContent).toContain("long average must cover more days");
  });

  it("names a version that is not in the store", async () => {
    show(true, changed, "nope");
    await waitFor(() => expect(screen.getByText(/No version nope is in the definition store/)).toBeTruthy());
  });
});
