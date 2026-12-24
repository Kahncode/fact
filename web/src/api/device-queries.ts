import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import type { Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";

// This browser as one of the person's devices to notify (docs/spec/notifications.md, On a device), and what it has in
// view, which decides what is worth a notification.

type Credentials = Schemas["PushCredentials"];

/** The key a browser subscribes with; an error where no device can be notified (a factory with no session secret). */
export const pushKeyQuery = queryOptions({
  queryKey: ["push-key"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/account/push-key");
    if (!response.ok || !data) throw refusal(error, response);
    return data.public_key;
  },
  staleTime: Infinity,
  retry: false,
});

/** Notify this browser from now on; its device's id. */
export async function addDevice(credentials: Credentials): Promise<number> {
  const { data, error, response } = await api.POST("/api/v1/account/devices", {
    body: { credentials },
  });
  if (!response.ok || !data) throw refusal(error, response);
  return data.id;
}

/** Keep the device's subscription current; false when the API holds no such device of this person any more. */
export async function updateDevice(id: number, credentials: Credentials): Promise<boolean> {
  const { error, response } = await api.PUT("/api/v1/account/devices/{device_id}", {
    params: { path: { device_id: id } },
    body: { credentials },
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
