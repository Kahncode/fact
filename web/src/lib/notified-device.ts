import { useQuery } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { useEffect, useSyncExternalStore } from "react";

import { addDevice, pushKeyQuery, removeDevice, updateDevice } from "@/api/device-queries";

// Notify this device (docs/spec/notifications.md, On a device): whether this browser is one of the person's devices.
// On, it holds a push subscription the API sends to, and `public/sw.js` shows what is sent. The device's id is kept in
// the browser: it is what "on" means here. The service worker is registered only once the switch is on.

const DEVICE_KEY = "fact.notified-device";
const CHANGED = "fact:notified-device";
const WORKER = "/sw.js";

/**
 * What the switch can do here: `home_screen` on an iPhone or iPad, which notifies only for an app on the Home Screen;
 * `blocked` once the person or the browser refused.
 */
export type DeviceState = "on" | "off" | "blocked" | "home_screen" | "unsupported";

function deviceId(): number | undefined {
  try {
    return Number(localStorage.getItem(DEVICE_KEY)) || undefined;
  } catch {
    return undefined; // storage refused (private mode): nothing can be turned on
  }
}

function remember(id: number | undefined) {
  if (id === undefined) localStorage.removeItem(DEVICE_KEY);
  else localStorage.setItem(DEVICE_KEY, String(id));
  window.dispatchEvent(new Event(CHANGED));
}

/** An iPhone, or an iPad, which says it is a Mac but has a touch screen. */
export function onIos(): boolean {
  return (
    /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.userAgent.includes("Macintosh") && navigator.maxTouchPoints > 1)
  );
}

function deviceState(): DeviceState {
  if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) {
    return onIos() ? "home_screen" : "unsupported";
  }
  if (Notification.permission === "denied") return "blocked";
  return deviceId() !== undefined && Notification.permission === "granted" ? "on" : "off";
}

function subscribe(onChange: () => void): () => void {
  const events = [CHANGED, "storage", "focus"]; // `focus`: back from the browser's settings, say
  for (const each of events) window.addEventListener(each, onChange);
  return () => {
    for (const each of events) window.removeEventListener(each, onChange);
  };
}

export function useDeviceState(): DeviceState {
  return useSyncExternalStore(subscribe, deviceState, () => "unsupported");
}

function base64url(raw: ArrayBuffer | null): string {
  const bytes = String.fromCharCode(...new Uint8Array(raw ?? new ArrayBuffer(0)));
  return btoa(bytes).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

/** This browser's push subscription for the API's key: the one it has, else a new one. */
async function subscription(publicKey: string) {
  await navigator.serviceWorker.register(WORKER);
  const { pushManager } = await navigator.serviceWorker.ready;
  let found = await pushManager.getSubscription();
  if (found && base64url(found.options.applicationServerKey) !== publicKey) {
    await found.unsubscribe(); // the API's key changed: what it sends to this one is refused
    found = null;
  }
  found ??= await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: publicKey });
  return {
    endpoint: found.endpoint,
    p256dh: base64url(found.getKey("p256dh")),
    auth_secret: base64url(found.getKey("auth")),
  };
}

/** Ask the browser, then notify this device; nothing changes when the person refuses. */
export async function turnOnDevice(publicKey: string): Promise<void> {
  // first, and at the click: a browser ignores a request that comes later
  const permission = await Notification.requestPermission();
  if (permission === "granted") remember(await addDevice(await subscription(publicKey)));
  else window.dispatchEvent(new Event(CHANGED));
}

/** Notify this device no more. The browser's side always ends, so what the API still sends reaches nothing. */
export async function turnOffDevice(): Promise<void> {
  const id = deviceId();
  if (id === undefined) return;
  try {
    await removeDevice(id);
  } finally {
    remember(undefined);
    const worker = await navigator.serviceWorker.getRegistration();
    await (await worker?.pushManager.getSubscription())?.unsubscribe();
    for (const shown of (await worker?.getNotifications()) ?? []) shown.close();
  }
}

/** At each visit: subscribe again if the subscription or the API's key changed, or if the API forgot the device. */
async function renewDevice(publicKey: string): Promise<void> {
  const id = deviceId();
  if (id === undefined) return;
  if (deviceState() !== "on") {
    await turnOffDevice(); // the browser's permission was taken back
    return;
  }
  const credentials = await subscription(publicKey);
  if (!(await updateDevice(id, credentials))) remember(await addDevice(credentials));
}

/** Keep this device's subscription current, and go where its notification leads; whether devices are notified here. */
export function useNotifiedDevice(enabled: boolean): boolean {
  const router = useRouter();
  const { data: publicKey } = useQuery({ ...pushKeyQuery, enabled });
  useEffect(() => {
    if (!publicKey) return;
    renewDevice(publicKey).catch(() => undefined); // out of reach: the next visit renews it
  }, [publicKey]);
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    const { serviceWorker } = navigator;
    const onMessage = (event: MessageEvent<{ open?: string } | null>) => {
      if (event.data?.open) router.history.push(event.data.open);
    };
    serviceWorker.addEventListener("message", onMessage);
    return () => {
      serviceWorker.removeEventListener("message", onMessage);
    };
  }, [router]);
  return publicKey !== undefined;
}
