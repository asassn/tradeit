import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneNotifications } from "../PhoneNotifications";

/** The switch says on only when a notification was accepted, and why when it cannot be. */

const ENDPOINT = "https://fcm.googleapis.com/fcm/send/x";

let held: { endpoint: string; toJSON: () => unknown; unsubscribe: () => Promise<boolean> } | null;
let posts: [string, unknown][];

function browser(options: { secure?: boolean; permission?: string; answer?: string } = {}) {
  const { secure = true, permission = "default", answer = "granted" } = options;
  const subscription = {
    endpoint: ENDPOINT,
    toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: "p", auth: "a" } }),
    unsubscribe: vi.fn(() => {
      held = null;
      return Promise.resolve(true);
    }),
  };
  const worker = {
    pushManager: {
      getSubscription: () => Promise.resolve(held),
      subscribe: vi.fn(() => {
        held = subscription;
        return Promise.resolve(subscription);
      }),
    },
  };
  vi.stubGlobal("isSecureContext", secure);
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", { permission, requestPermission: () => Promise.resolve(answer) });
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: {
      getRegistration: () => Promise.resolve(worker),
      register: () => Promise.resolve(worker),
      ready: Promise.resolve(worker),
    },
  });
  return { subscription, worker };
}

function service(options: { status?: number; devices?: number; refuse?: string } = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const answer = (status: number, body: unknown) =>
        Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
      if (init) {
        posts.push([url.slice(url.indexOf("/notifications")), JSON.parse(String(init.body))]);
        return options.refuse ? answer(502, { detail: options.refuse }) : answer(200, { on: true });
      }
      return answer(options.status ?? 200, { public_key: "KEY", devices: options.devices ?? 0 });
    }),
  );
}

beforeEach(() => {
  held = null;
  posts = [];
});
afterEach(() => vi.unstubAllGlobals());

const turnOn = () => screen.findByRole("button", { name: "Turn on notifications" });

describe("the nightly notification switch", () => {
  it("gives the browser the service's key, then the service the browser's address", async () => {
    const { worker } = browser();
    service();
    render(<PhoneNotifications />);
    fireEvent.click(await turnOn());
    await screen.findByRole("button", { name: "Turn off notifications" });
    expect(worker.pushManager.subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: "KEY",
    });
    expect(posts).toEqual([
      ["/notifications/on", { endpoint: ENDPOINT, keys: { p256dh: "p", auth: "a" } }],
    ]);
  });

  it("stays off, and undoes the browser's half, when the first one is refused", async () => {
    const { subscription } = browser();
    service({ refuse: "the browser's notification service did not accept it" });
    render(<PhoneNotifications />);
    fireEvent.click(await turnOn());
    expect(await screen.findByRole("alert")).toHaveTextContent("did not accept it");
    await turnOn();
    expect(subscription.unsubscribe).toHaveBeenCalled();
  });

  it("is off when the service no longer holds this browser", async () => {
    held = browser().subscription;
    service({ devices: 0 });
    render(<PhoneNotifications />);
    await turnOn();
  });

  it("tells the service to forget before the browser does", async () => {
    held = browser({ permission: "granted" }).subscription;
    service({ devices: 1 });
    render(<PhoneNotifications />);
    fireEvent.click(await screen.findByRole("button", { name: "Turn off notifications" }));
    await turnOn();
    expect(posts).toEqual([["/notifications/off", { endpoint: ENDPOINT }]]);
  });

  it("says what to do on a plain http address, where no browser would ask", async () => {
    browser({ secure: false });
    service();
    render(<PhoneNotifications />);
    expect(await screen.findByText(/Open TradeIt at its https address/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says they are blocked when the answer was no", async () => {
    browser({ answer: "denied" });
    service();
    render(<PhoneNotifications />);
    fireEvent.click(await turnOn());
    expect(await screen.findByText(/blocked in this browser/)).toBeInTheDocument();
    expect(posts).toEqual([]);
  });

  it("shows nothing on a copy without them", async () => {
    browser();
    service({ status: 501 });
    const { container } = render(<PhoneNotifications />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
