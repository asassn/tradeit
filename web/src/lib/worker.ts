/**
 * Fetch the newest `sw.js` whenever the app opens, if this browser runs one.
 *
 * Left to itself the browser kept the old one: on 2026-12-16 a tap still opened
 * the home screen after the app had been reopened with the fix in place. The
 * worker acts with the page closed, so a stale one cannot be seen from here.
 *
 * Never registers one. That is the notification switch's to do, when asked.
 */
export async function refreshWorker(): Promise<void> {
  if (!("serviceWorker" in navigator)) return;
  try {
    await (await navigator.serviceWorker.getRegistration())?.update();
  } catch {
    /* Offline, or the Mac is asleep: the one already here goes on working. */
  }
}
