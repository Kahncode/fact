import { useEffect, useSyncExternalStore } from "react";

import type { Schemas } from "@/api/client";
import { browserId, newId, sayInView } from "@/api/device-queries";

// What this tab has in view, told to the API (docs/spec/notifications.md, On a device): nothing notifies the devices of a
// person who is using fact, nor a chat's reply those of one who has the chat before them, and the device they last used
// is notified first. Said while the page is visible,
// again before the API stops believing it (`fact.api.push.delivery.SEEN_FOR`), and taken back as it is hidden.

export const SAY_EVERY_MS = 30_000;
/** How long after a key, a click or a scroll the person still uses fact: the API's `IN_USE_FOR` (`fact.api.routers.push`). */
export const IN_USE_MS = 120_000;
const USES = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

type View = Schemas["ViewIn"] | null; // null: nothing

const tab = newId();

let views: readonly { runId: string }[] = [];
let chatRunId: string | undefined; // the last of `views`
const followers = new Set<() => void>(); // of `chatRunId`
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

/** The chat this page, or the popup over it, shows, by its run, for as long as the calling component is shown. */
export function useChatInView(runId: string | undefined) {
  useEffect(() => {
    if (runId === undefined) return undefined;
    // the popup's chat and a Chats page's take turns, and the one going may leave after the other came
    const view = { runId };
    views = [...views, view];
    showLast();
    return () => {
      views = views.filter((each) => each !== view);
      showLast();
    };
  }, [runId]);
}

function showLast() {
  chatRunId = views.at(-1)?.runId;
  for (const each of followers) each();
  say?.();
}

function follow(onChange: () => void): () => void {
  followers.add(onChange);
  return () => followers.delete(onChange);
}

/** The run of the chat this tab shows, if any. */
export function useShownChat(): string | undefined {
  return useSyncExternalStore(follow, () => chatRunId);
}

function tell() {
  const unused = Date.now() - usedAt;
  const visible = document.visibilityState === "visible";
  if (visible && (unused < IN_USE_MS || chatRunId !== undefined)) {
    said = true;
    void send({
      chat_run_id: chatRunId ?? null,
      browser: browserId(),
      used_s_ago: unused / 1000,
    });
  } else if (said) {
    said = false;
    void send(null);
  }
}

/** Tell the API what this tab has in view; off for whoever is no person of fact's. */
export function useSayInView(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    usedAt = Date.now(); // the person just opened the page
    const onUse = () => {
      // said at once after a pause: they may come from another device, which was the one they last used
      const idle = Date.now() - usedAt >= SAY_EVERY_MS;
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
