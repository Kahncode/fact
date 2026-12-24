import { vi } from "vitest";

// A browser that can notify, for the tests of Notify this device: jsdom has no service worker, push or notifications.

export const PUBLIC_KEY = "AQID"; // the bytes 1, 2, 3

export interface FakeBrowser {
  /** What the person answers when the browser asks. */
  answer: NotificationPermission;
  /** The endpoint of the subscription it holds, if any. */
  endpoint: string | undefined;
  /** Send the page a message, as the service worker does. */
  message: (data: unknown) => void;
}

export function fakeBrowser(): FakeBrowser {
  const listeners = new Set<(event: { data: unknown }) => void>();
  const browser: FakeBrowser = {
    answer: "granted",
    endpoint: undefined,
    message: (data) => {
      for (const each of listeners) each({ data });
    },
  };
  let made = 0;
  const held = (endpoint: string) => ({
    endpoint,
    options: { applicationServerKey: new Uint8Array([1, 2, 3]).buffer },
    getKey: () => new Uint8Array([4]).buffer,
    unsubscribe: () => {
      browser.endpoint = undefined;
      return Promise.resolve(true);
    },
  });
  const registration = {
    pushManager: {
      getSubscription: () => Promise.resolve(browser.endpoint ? held(browser.endpoint) : null),
      subscribe: () => {
        made += 1;
        browser.endpoint = `https://push.test/${String(made)}`;
        return Promise.resolve(held(browser.endpoint));
      },
    },
    getNotifications: () => Promise.resolve([]),
  };
  const api = {
    permission: "default" as NotificationPermission,
    requestPermission: () => {
      api.permission = browser.answer;
      return Promise.resolve(browser.answer);
    },
  };
  vi.stubGlobal("Notification", api);
  vi.stubGlobal("PushManager", vi.fn());
  // on the navigator itself: jsdom's own getters refuse an object made from it
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: {
      register: () => Promise.resolve(registration),
      ready: Promise.resolve(registration),
      getRegistration: () => Promise.resolve(registration),
      addEventListener: (_: string, listener: (event: { data: unknown }) => void) =>
        listeners.add(listener),
      removeEventListener: (_: string, listener: (event: { data: unknown }) => void) =>
        listeners.delete(listener),
    },
  });
  return browser;
}

/** Take the fake browser away: jsdom's again. */
export function forgetBrowser(): void {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "serviceWorker");
}
