import { useMemo, useSyncExternalStore } from "react";

import { NEW_CHAT } from "@/lib/chats";
import type { AboutRef } from "@/lib/page-about";

// The chat over the page (docs/spec/ui-chats.md, A chat over any page): which one, and whether it is open. Kept in the
// browser tab's session storage, so a reload brings it back and each tab has its own. A phone keeps its chat here too,
// shown full screen in the popup's place.

export interface PopupChat {
  project: string;
  /** Its `$key` in the chats' addresses (`@/lib/chats`): `new` before its first message. */
  key: string;
  /** What a new chat is about; once started, its task says it. */
  about?: AboutRef | undefined;
  /** It has had a run: without one it is no settled chat, though no list holds it. */
  begun?: boolean | undefined;
}

export interface PopupState {
  open: boolean;
  chat?: PopupChat | undefined;
  /** The last chat shown here of each project, by its name: the one the icon opens on that project's pages. */
  last?: Partial<Record<string, PopupChat>>;
  /** How many times the person opened it: opened again while open, it takes the focus again. */
  times?: number;
}

const KEY = "fact:chat-popup";
const CLOSED: PopupState = { open: false };

const followers = new Set<() => void>();
let unkept: string | null = null; // where the storage is refused (private mode)

function stored(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return unkept;
  }
}

function parsed(text: string | null): PopupState {
  return text === null ? CLOSED : (JSON.parse(text) as PopupState);
}

/** The popup as it is now. */
export function readPopup(): PopupState {
  return parsed(stored());
}

export function writePopup(state: PopupState) {
  const text = JSON.stringify(state);
  try {
    sessionStorage.setItem(KEY, text);
  } catch {
    unkept = text;
  }
  for (const each of followers) each();
}

function follow(onChange: () => void): () => void {
  followers.add(onChange);
  return () => followers.delete(onChange);
}

export function usePopup(): PopupState {
  const text = useSyncExternalStore(follow, stored);
  return useMemo(() => parsed(text), [text]);
}

/** `state` with `chat` as the one shown, and its project's last. */
function showing(state: PopupState, chat: PopupChat): PopupState {
  return { ...state, chat, last: { ...state.last, [chat.project]: chat } };
}

/** Keep `chat` as the last, shown full screen on a narrow window: the popup stays as it is. */
export function keepChat(chat: PopupChat) {
  writePopup(showing(readPopup(), chat));
}

let wantsFocus = false;

/** Show `chat` in the popup, which takes the focus. */
export function openPopup(chat: PopupChat) {
  wantsFocus = true;
  const state = readPopup();
  const before = state.last?.[chat.project];
  const same = before?.key === chat.key;
  const begun = chat.begun ?? (same && before.begun);
  const times = (state.times ?? 0) + 1;
  writePopup({ ...showing(state, { ...chat, begun }), open: true, times });
}

/** Whether the popup was just opened by the person, asked once: one a reload or a page brings back takes no focus. */
export function takeFocus(): boolean {
  const wanted = wantsFocus;
  wantsFocus = false;
  return wanted;
}

/** Hide it: its chat goes on, and what was typed stays. */
export function closePopup() {
  writePopup({ ...readPopup(), open: false });
}

/** Change what is kept of the chat `project` and `key`, if it is still the popup's. */
export function changePopupChat(
  { project, key }: Pick<PopupChat, "project" | "key">,
  change: Partial<PopupChat>,
) {
  const state = readPopup();
  if (state.chat?.project !== project || state.chat.key !== key) return;
  writePopup(showing(state, { ...state.chat, ...change }));
}

/** Whether the page at `pathname` is one of the Chats pages, which show chats whole: the popup hides there. */
export function isChatsPath(pathname: string): boolean {
  return /^\/(projects\/[^/]+\/)?chats(\/|$)/.test(pathname);
}

/** Whether the chat has a first message still to come. */
export function isNew(chat: Pick<PopupChat, "key">): boolean {
  return chat.key === NEW_CHAT;
}
