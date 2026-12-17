import { afterEach, describe, expect, it, vi } from "vitest";
import { refreshWorker } from "../worker";

const browser = (value: unknown) =>
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value });

afterEach(() => {
  Reflect.deleteProperty(navigator, "serviceWorker");
});

describe("keeping the phone's half up to date", () => {
  it("asks for the newest where one is installed", async () => {
    const update = vi.fn(() => Promise.resolve());
    browser({ getRegistration: () => Promise.resolve({ update }) });
    await refreshWorker();
    expect(update).toHaveBeenCalledOnce();
  });

  it("installs nothing where notifications were never turned on", async () => {
    const register = vi.fn();
    browser({ register, getRegistration: () => Promise.resolve(undefined) });
    await refreshWorker();
    expect(register).not.toHaveBeenCalled();
  });

  it("does not stop the app when it cannot, or when there is no such thing", async () => {
    await expect(refreshWorker()).resolves.toBeUndefined();
    const update = () => Promise.reject(new Error("offline"));
    browser({ getRegistration: () => Promise.resolve({ update }) });
    await expect(refreshWorker()).resolves.toBeUndefined();
  });
});
