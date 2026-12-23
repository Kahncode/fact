import { useSyncExternalStore } from "react";

// Where a person's chats run (docs/spec/ui-chats.md, In fact or with your agent): in fact, as a run of the project, or
// with their own coding agent, from a prompt they copy. One choice for every chat, remembered in the browser
// (localStorage) and nowhere else; a browser that remembers nothing runs them in fact.

export type ChatPlace = "fact" | "your_agent";

export const CHAT_PLACE_KEY = "fact:chat-place";
const CHANGED = "fact:chat-place";

// storage refused (private mode): the choice holds for this page only
let unsaved: ChatPlace | undefined;

/** The remembered choice, in fact when there is none. */
export function chatPlace(): ChatPlace {
  try {
    return localStorage.getItem(CHAT_PLACE_KEY) === "your_agent" ? "your_agent" : "fact";
  } catch {
    return unsaved ?? "fact";
  }
}

/** Remember a choice: every chat button follows it at once. */
export function rememberChatPlace(place: ChatPlace) {
  try {
    localStorage.setItem(CHAT_PLACE_KEY, place);
  } catch {
    unsaved = place;
  }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** The remembered choice, re-rendering when it changes (here or in another tab). */
export function useChatPlace(): ChatPlace {
  return useSyncExternalStore(subscribe, chatPlace, () => "fact");
}
