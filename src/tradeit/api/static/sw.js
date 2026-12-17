/*
 * The part of TradeIt a phone runs when a notification arrives, with the page
 * closed. Plain JavaScript in public/ rather than part of the bundle: it must
 * keep one address, and the bundle's files change names at every build.
 *
 * It caches nothing. A screen shown from a cache would be old prices that look
 * like today's.
 */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let said = {};
  try {
    said = event.data ? event.data.json() : {};
  } catch {
    /* shown as the fallback below */
  }
  // Always shown, even unreadable: a browser withdraws the permission of a
  // page that is woken and shows nothing.
  event.waitUntil(
    self.registration.showNotification(said.title || "TradeIt", {
      body: said.body || "Open TradeIt to see last night's run.",
      data: { opens: said.opens },
      // No tag: two nights unread are two notifications, not the second
      // quietly replacing the first.
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  // The whole text is on the Notifications page: the phone shows part of it, and
  // forgets it here. Until 2026-12-16 this opened Today, where it was not.
  const one = event.notification.data?.opens;
  const at = one ? `/${encodeURIComponent(one)}` : "";
  // A fresh address each time, so a page left open since yesterday is loaded
  // again: changing only the part after the # would leave it showing yesterday.
  const home = new URL(`./?at=${Date.now()}#/notifications${at}`, self.registration.scope).href;
  event.waitUntil(
    (async () => {
      const [page] = await self.clients.matchAll({ type: "window" });
      try {
        if (page) return await (await page.focus()).navigate(home);
      } catch {
        /* the open page could not be reused; open another */
      }
      return self.clients.openWindow(home);
    })(),
  );
});
