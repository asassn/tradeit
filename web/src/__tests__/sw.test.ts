import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";

/** The phone's half, which runs with the page closed and so in no other test. */

const SOURCE = readFileSync(join(import.meta.dirname, "../../public/sw.js"), "utf8");
const SCOPE = "https://mac.example.ts.net/";

type Handler = (event: Record<string, unknown>) => void;

function worker(pages: unknown[] = []) {
  const on: Record<string, Handler> = {};
  const self = {
    addEventListener: (name: string, handler: Handler) => (on[name] = handler),
    registration: { scope: SCOPE, showNotification: vi.fn(() => Promise.resolve()) },
    clients: { matchAll: () => Promise.resolve(pages), openWindow: vi.fn() },
  };
  new Function("self", SOURCE)(self);
  const fire = async (name: string, event: Record<string, unknown>) => {
    let work: unknown;
    on[name]!({ ...event, waitUntil: (p: unknown) => (work = p) });
    await work;
  };
  return { self, fire };
}

const tapped = (data: unknown) => ({ notification: { close: vi.fn(), data } });

describe("the phone's half of a notification", () => {
  it("shows what was sent, and remembers which one it is", async () => {
    const { self, fire } = worker();
    await fire("push", { data: { json: () => ({ title: "T", body: "B", opens: "ID" }) } });
    expect(self.registration.showNotification).toHaveBeenCalledWith("T", {
      body: "B",
      data: { opens: "ID" },
    });
  });

  it("shows something even when it cannot read it", async () => {
    const { self, fire } = worker();
    await fire("push", { data: { json: () => { throw new Error("not json"); } } });
    expect(self.registration.showNotification).toHaveBeenCalledWith("TradeIt", expect.anything());
  });

  it("opens the whole text of the one tapped, not the home screen", async () => {
    const { self, fire } = worker();
    await fire("notificationclick", tapped({ opens: "20261217T031509Z" }));
    const url = new URL(self.clients.openWindow.mock.calls[0]![0] as string);
    expect(url.origin + url.pathname).toBe(SCOPE);
    expect(url.hash).toBe("#/notifications/20261217T031509Z");
  });

  it("opens the list for one that names none, including one sent before this", async () => {
    const { self, fire } = worker();
    await fire("notificationclick", tapped(undefined));
    expect(self.clients.openWindow.mock.calls[0]![0]).toMatch(/#\/notifications$/);
  });

  it("reuses a page already open, loading it again", async () => {
    const navigate = vi.fn(() => Promise.resolve());
    const { self, fire } = worker([{ focus: () => Promise.resolve({ navigate }) }]);
    await fire("notificationclick", tapped({ opens: "ID" }));
    expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/\?at=\d+#\/notifications\/ID$/));
    expect(self.clients.openWindow).not.toHaveBeenCalled();
  });
});
