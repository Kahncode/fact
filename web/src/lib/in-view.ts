import { useEffect } from "react";

import type { Schemas } from "@/api/client";
import { sayInView } from "@/api/device-queries";

// What this tab has in view, told to the API (docs/spec/notifications.md, On a device): a chat's reply notifies no one
// who has the chat before them, and nothing else notifies a person who is using fact. Said while the page is visible,
// again before the API stops believing it (`fact.api.push.delivery.SEEN_FOR`), and taken back as it is hidden.

export const SAY_EVERY_MS = 30_000;
export const IN_USE_MS = 120_000; // how long after a key, a click or a scroll the person still uses fact
const USES = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

type View = Schemas["ViewIn"] | null; // null: nothing

const tab = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
  byte.toString(16).padStart(2, "0"),
).join("");

let chatRunId: string | undefined;
let usedAt = 0;
let said = false; // whether the API holds something in view for this tab
let say: (() => void) | undefined; // while `useSayInView` is on
let next: { view: View } | undefined; // the latest word, not sent yet
let sending = false;

/**
 * Send the tab's latest word, one request at a time: two at once could be stored in either order. It leaves once the
 * code running now is done, so going from one chat to another says the second alone.
 */
async function send(view: View) {
  next = { view };
  if (sending) return;
  sending = true;
  await Promise.resolve();
  while (next) {
    const word: { view: View } = next;
    next = undefined;
    await sayInView(tab, word.view);
  }
  sending = false;
}

/** The chat this page shows, by its run, for as long as the calling component is mounted. */
export function useChatInView(runId: string | undefined) {
  useEffect(() => {
    chatRunId = runId;
    say?.();
    return () => {
      chatRunId = undefined;
      say?.();
    };
  }, [runId]);
}

function tell() {
  const inUse = Date.now() - usedAt < IN_USE_MS;
  const visible = document.visibilityState === "visible";
  if (visible && (inUse || chatRunId !== undefined)) {
    said = true;
    void send({ chat_run_id: chatRunId ?? null, in_use: inUse });
  } else if (said) {
    said = false;
    void send(null);
  }
}

/** Tell the API what this tab has in view; off where no device is notified. */
export function useSayInView(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    usedAt = Date.now(); // the person just opened the page
    const onUse = () => {
      const idle = Date.now() - usedAt >= IN_USE_MS;
      usedAt = Date.now();
      if (idle) tell();
    };
    const onLeave = () => {
      if (!said && !next) return;
      said = false;
      next = undefined; // the page ends: its last word waits for no other
      void sayInView(tab, null);
    };
    say = tell;
    tell();
    const timer = setInterval(tell, SAY_EVERY_MS);
    for (const each of USES) document.addEventListener(each, onUse, { passive: true });
    document.addEventListener("visibilitychange", tell);
    window.addEventListener("pagehide", onLeave);
    return () => {
      say = undefined;
      clearInterval(timer);
      for (const each of USES) document.removeEventListener(each, onUse);
      document.removeEventListener("visibilitychange", tell);
      window.removeEventListener("pagehide", onLeave);
      if (said) void send(null);
      said = false;
    };
  }, [enabled]);
}
