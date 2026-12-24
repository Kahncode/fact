import { useSyncExternalStore } from "react";

import { onIos } from "@/lib/notified-device";

// Install fact (docs/spec/notifications.md, On a device): whether this browser can install fact as an app. A browser
// says so with `beforeinstallprompt`, whose event opens its install prompt, once. The event is kept from the app's
// start, as it can fire before the user menu exists; the browser's own offer is left alone.

/** Chromium's event, which TypeScript's DOM types do not have. */
interface InstallOffer extends Event {
  prompt: () => Promise<unknown>;
}

/** What the row can do here: `home_screen` on an iPhone or iPad, where only the person can add fact, from Share. */
export type InstallState = "offered" | "home_screen" | "none";

const CHANGED = "fact:install-offer";
let offer: InstallOffer | undefined;

function keep(next: InstallOffer | undefined) {
  offer = next;
  window.dispatchEvent(new Event(CHANGED));
}

/** Keep the browser's offer to install, until it is used or fact is installed. Returns the unsubscribe. */
export function followInstallOffer(): () => void {
  const onOffer = (event: Event) => {
    keep(event as InstallOffer);
  };
  const onInstalled = () => {
    keep(undefined);
  };
  window.addEventListener("beforeinstallprompt", onOffer);
  window.addEventListener("appinstalled", onInstalled);
  return () => {
    window.removeEventListener("beforeinstallprompt", onOffer);
    window.removeEventListener("appinstalled", onInstalled);
    keep(undefined);
  };
}

/** Whether this window is the installed app; `navigator.standalone` is Safari's own, on an iPhone or iPad. */
function installed(): boolean {
  return (
    ("standalone" in navigator && navigator.standalone === true) ||
    // jsdom has no `matchMedia`
    (typeof window.matchMedia === "function" &&
      window.matchMedia("(display-mode: standalone)").matches)
  );
}

function installState(): InstallState {
  if (installed()) return "none";
  if (offer) return "offered";
  return onIos() ? "home_screen" : "none";
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
  };
}

export function useInstallState(): InstallState {
  return useSyncExternalStore(subscribe, installState, () => "none");
}

/** Open the browser's install prompt. Its event prompts only once, so the offer goes with it. */
export function promptInstall(): void {
  const used = offer;
  keep(undefined);
  used?.prompt().catch(() => undefined); // the browser withdrew it: it fires another when it offers again
}
