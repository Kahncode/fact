import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import type { Schemas } from "@/api/client";
import { answered, refusal } from "@/api/refusal";

// This browser as one of the person's devices to notify (docs/spec/notifications.md, On a device), and what it has in
// view, which decides what is worth a notification and what shows as a card in fact.

type Credentials = Schemas["PushCredentials"];
export type ReadyChat = Schemas["ReadyChatOut"];

const BROWSER_KEY = "fact.browser";

/** An id made of 32 hexadecimal digits. */
export function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

const unkept = newId();

/** This browser's own id, the same in all its tabs: which device the person last used fact on. */
export function browserId(): string {
  try {
    const known = localStorage.getItem(BROWSER_KEY);
    if (known) return known;
    localStorage.setItem(BROWSER_KEY, unkept);
  } catch {
    // storage refused (private mode): the tab's alone
  }
  return unkept;
}

/**
 * The chats that wait on this person, each with whether its reply shows as a card here (docs/spec/notifications.md,
 * While fact is in front). Refused to whoever is no person of fact's: an API token, a local `fact dev` session.
 */
export const readyChatsQuery = queryOptions({
  queryKey: ["ready-chats"],
  queryFn: () =>
    answered(
      api.GET("/api/v1/account/ready-chats", { params: { query: { browser: browserId() } } }),
    ),
  retry: false,
});

/** The key a browser subscribes with; an error where no device can be notified (a factory with no session secret). */
export const pushKeyQuery = queryOptions({
  queryKey: ["push-key"],
  queryFn: async () => {
    const data = await answered(api.GET("/api/v1/account/push-key"));
    return data.public_key;
  },
  staleTime: Infinity,
  retry: false,
});

/** Notify this browser from now on; its device's id. */
export async function addDevice(credentials: Credentials): Promise<number> {
  const data = await answered(
    api.POST("/api/v1/account/devices", {
      body: { credentials, browser: browserId() },
    }),
  );
  return data.id;
}

/** Keep the device's subscription current; false when the API holds no such device of this person any more. */
export async function updateDevice(id: number, credentials: Credentials): Promise<boolean> {
  const { error, response } = await api.PUT("/api/v1/account/devices/{device_id}", {
    params: { path: { device_id: id } },
    body: { credentials, browser: browserId() },
  });
  if (response.status === 404 || response.status === 409) return false;
  if (!response.ok) throw refusal(error, response);
  return true;
}

export async function removeDevice(id: number): Promise<void> {
  const { error, response } = await api.DELETE("/api/v1/account/devices/{device_id}", {
    params: { path: { device_id: id } },
  });
  if (!response.ok && response.status !== 404) throw refusal(error, response);
}

const VIEW_TIMEOUT_MS = 10_000; // a tab's next word waits for this one

/** Say what this tab has in view; null: nothing, it is hidden. Best effort: the next word follows within seconds. */
export async function sayInView(tab: string, view: Schemas["ViewIn"] | null): Promise<void> {
  const params = { path: { view_id: tab } };
  const signal = AbortSignal.timeout(VIEW_TIMEOUT_MS);
  try {
    // `keepalive`: the last word goes out while the page closes
    await (view
      ? api.PUT("/api/v1/account/views/{view_id}", { params, body: view, signal })
      : api.DELETE("/api/v1/account/views/{view_id}", { params, keepalive: true, signal }));
  } catch {
    // the API is out of reach
  }
}
