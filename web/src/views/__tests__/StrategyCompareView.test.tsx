import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Comparison } from "@/lib/api";
import { StrategyCompareView } from "../StrategyCompareView";
import { storedVersion } from "./strategyFixtures";

function show(body: Comparison) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(body) } as Response)),
  );
  render(
    <MemoryRouter initialEntries={["/strategies/compare?a=x&b=y"]}>
      <StrategyCompareView />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StrategyCompareView", () => {
  it("marks what differs, keeps each record with its version, and ranks nothing", async () => {
    const a = {
      ...storedVersion({ version: 3, digest: "aaaa", state_label: "Draft", runs: false }),
      fields: [
        { key: "fast", label: "Short average", value: "20 days" },
        { key: "slow", label: "Long average", value: "200 days" },
      ],
      findings: [],
      trials: [],
    };
    const b = {
      ...storedVersion(),
      fields: [
        { key: "fast", label: "Short average", value: "50 days" },
        { key: "slow", label: "Long average", value: "200 days" },
      ],
      findings: [{ source: "doc.md", recorded: "2026-11-29", text: "It earned less than cash.", caveat: null }],
      trials: [],
    };
    show({
      available: true,
      a,
      b,
      differs: ["fast"],
      same_strategy: true,
      results_note: "No registered trial has tested either version.",
    });
    await waitFor(() => expect(screen.getByText("Version 3 against version 2")).toBeTruthy());
    expect(screen.getAllByText("differs")).toHaveLength(1);
    expect(screen.getByText("None recorded for this version.")).toBeTruthy();
    expect(screen.getByText("It earned less than cash.")).toBeTruthy();
    expect(screen.getByText(/No registered trial has tested either version/)).toBeTruthy();
    expect(screen.queryByText(/better|winner|score/i)).toBeNull();
  });

  it("says which version is missing", async () => {
    show({ available: false, note: "not in the store: nope" });
    await waitFor(() => expect(screen.getByText(/Not in the store: nope/)).toBeTruthy());
  });
});
