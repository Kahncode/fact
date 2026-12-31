// fact's service worker (docs/as-built/web-app.md, Notify this device): it keeps this device's two notifications, one for the
// chats and one for everything else, as the API last sent them, and opens what each is about. It caches nothing: fact does not work offline.

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

/** Show what the API sent, `{group, count, title, body, url, alert}`; nothing of its group waits at a `count` of 0. */
async function show({ group, count, title, body, url, alert }) {
  const tag = `fact-${group}`; // one per group: what comes next takes its notification's place
  const held = await self.registration.getNotifications({ tag });
  if (count === 0 && held.length === 0) return;
  // At 0 too, silently, before it closes: Safari ends the subscription of a site whose messages show nothing
  await self.registration.showNotification(title, {
    body,
    tag,
    icon: "/brand/avatar.png",
    data: { url },
    renotify: alert,
    silent: !alert,
  });
  if (count > 0) return;
  for (const each of await self.registration.getNotifications({ tag })) each.close();
}

/** Open `url` in a window of fact that is open, else in a new one. */
async function open(url) {
  const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const shown = windows.find((each) => each.visibilityState === "visible") ?? windows[0];
  if (!shown) {
    await self.clients.openWindow(url);
    return;
  }
  await shown.focus();
  shown.postMessage({ open: url }); // the app goes there itself: a reload would lose a message half written
}

self.addEventListener("push", (event) => {
  event.waitUntil(show(event.data.json()));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(open(event.notification.data.url));
});
