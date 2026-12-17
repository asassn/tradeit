import { useCallback, useEffect, useState } from "react";
import { ApiError, getNotifications, notificationsOff, notificationsOn } from "@/lib/api";
import "./PhoneNotifications.css";

/**
 * The switch for the notification sent after each trading day (ADR-0043).
 *
 * It says why when it cannot be turned on. Each reason has a different remedy
 * and they look the same from outside: the browser simply has no permission to
 * ask, and says nothing about it.
 */
type State =
  | "loading"
  /** This copy of the dashboard was not started with notifications. */
  | "absent"
  /** Browsers allow notifications only over https. */
  | "insecure"
  | "unsupported"
  | "blocked"
  | "off"
  | "on";

const SAYS: Record<Exclude<State, "loading" | "absent">, string> = {
  insecure:
    "This browser allows notifications only from a secure address. Open TradeIt at its https address, then turn them on here.",
  unsupported: "This browser cannot receive notifications. Chrome on the phone can.",
  blocked:
    "Notifications from TradeIt are blocked in this browser. Allow them in its settings for this site, then come back.",
  off: "Get a summary on this device after each trading day: how each portfolio moved, what it traded, and company news. If the nightly run fails, the notification says so.",
  on: "On for this device. A summary arrives after each trading day, usually by 10:30 pm. No notification after a trading day means the Mac was off or the run did not finish.",
};

async function subscribed(): Promise<PushSubscription | null> {
  const worker = await navigator.serviceWorker.getRegistration();
  return (await worker?.pushManager.getSubscription()) ?? null;
}

export function PhoneNotifications() {
  const [state, setState] = useState<State>("loading");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const look = async (): Promise<State> => {
      const held = await getNotifications();
      if (live) setKey(held.public_key);
      if (!window.isSecureContext) return "insecure";
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) return "unsupported";
      if (Notification.permission === "denied") return "blocked";
      // Both sides must hold it. The service drops a browser whose address
      // stopped working, and the browser is not told.
      return (await subscribed()) && held.devices > 0 ? "on" : "off";
    };
    look()
      .then((next) => live && setState(next))
      .catch((e: unknown) => {
        if (!live) return;
        setState("absent");
        // 501 is a copy without them, which is nothing to report.
        if (!(e instanceof ApiError && (e.status === 501 || e.status === 404))) {
          setError("Could not check whether notifications are on.");
        }
      });
    return () => {
      live = false;
    };
  }, []);

  const turnOn = useCallback(async () => {
    setBusy(true);
    setError(null);
    let made: PushSubscription | null = null;
    try {
      const answer = await Notification.requestPermission();
      if (answer !== "granted") {
        setState(answer === "denied" ? "blocked" : "off");
        return;
      }
      await navigator.serviceWorker.register("./sw.js");
      const worker = await navigator.serviceWorker.ready;
      // One made with an older key cannot be reused and refuses to be replaced.
      await (await worker.pushManager.getSubscription())?.unsubscribe();
      made = await worker.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      });
      await notificationsOn(made.toJSON());
      setState("on");
    } catch (e) {
      await made?.unsubscribe().catch(() => undefined);
      setState("off");
      setError(`They could not be turned on: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }, [key]);

  const turnOff = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const held = await subscribed();
      if (held) {
        await notificationsOff(held.endpoint);
        await held.unsubscribe();
      }
      setState("off");
    } catch (e) {
      setError(`They could not be turned off: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }, []);

  if (state === "loading" || (state === "absent" && !error)) return null;
  return (
    <section className="phone" aria-labelledby="phone-title">
      <h2 className="phone__title" id="phone-title">
        Nightly notification
      </h2>
      {state !== "absent" && <p className="phone__says">{SAYS[state]}</p>}
      {(state === "off" || state === "on") && (
        <button
          type="button"
          className={`phone__button${state === "off" ? " phone__button--main" : ""}`}
          disabled={busy}
          onClick={() => void (state === "off" ? turnOn() : turnOff())}
        >
          {state === "off"
            ? busy
              ? "Turning on…"
              : "Turn on notifications"
            : busy
              ? "Turning off…"
              : "Turn off notifications"}
        </button>
      )}
      {error && (
        <p className="phone__error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
