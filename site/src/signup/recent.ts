// "The same address twice in an hour sends one mail": a mark per address that lasts an hour. No database: on Pages
// the mark is a Cache API entry (kept per Cloudflare location, so it is a brake on repeats, not a global lock); the
// local preview keeps it in memory.

/** One hour, in seconds: an address marked within it gets no second mail. */
export const RESEND_WINDOW = 60 * 60;

export interface RecentSends {
  /** Whether `key` was marked within the window. */
  seen(key: string): Promise<boolean>;
  mark(key: string): Promise<void>;
}

/** Marks in the Cache API, under a URL that is never served. */
export function cacheRecentSends(cacheName = "subscribe-recent"): RecentSends {
  const url = (key: string) => `https://recent.subscribe.invalid/${key}`;
  return {
    async seen(key) {
      return (await (await caches.open(cacheName)).match(url(key))) !== undefined;
    },
    async mark(key) {
      const response = new Response("", {
        headers: { "Cache-Control": `max-age=${String(RESEND_WINDOW)}` },
      });
      await (await caches.open(cacheName)).put(url(key), response);
    },
  };
}

/** Marks in memory, against the clock `now` (milliseconds): the local preview and the tests. */
export function memoryRecentSends(now: () => number = Date.now): RecentSends {
  const marks = new Map<string, number>();
  return {
    seen(key) {
      const at = marks.get(key);
      return Promise.resolve(at !== undefined && now() - at < RESEND_WINDOW * 1000);
    },
    mark(key) {
      marks.set(key, now());
      return Promise.resolve();
    },
  };
}
