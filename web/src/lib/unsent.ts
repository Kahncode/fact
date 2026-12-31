import { createContext, useContext, useState, useSyncExternalStore } from "react";

// What the person typed in each chat and did not send (docs/spec/ui-chats.md, A chat over any page), by the chat's
// project and key (`chatId`): kept in the browser tab's session storage, so another chat in its place, its page or a
// reload loses none of it, and the popup and the chat's page show the same text. It is one
// person's: signing out, or another person signing in, forgets it.

const PREFIX = "fact:unsent:";
const OWNER = "fact:unsent-owner";

const followers = new Set<() => void>();
const unkept = new Map<string, string>(); // where the storage is refused (private mode)

/** The opened chat, a new one included; undefined for a composer in no opened chat, whose text lasts as long as it. */
export const UnsentChatContext = createContext<string | undefined>(undefined);

function read(chat: string): string | undefined {
  try {
    return sessionStorage.getItem(PREFIX + chat) ?? undefined;
  } catch {
    return unkept.get(chat);
  }
}

function write(chat: string, text: string | undefined) {
  try {
    if (text === undefined) sessionStorage.removeItem(PREFIX + chat);
    else sessionStorage.setItem(PREFIX + chat, text);
  } catch {
    if (text === undefined) unkept.delete(chat);
    else unkept.set(chat, text);
  }
  for (const each of followers) each();
}

/** Signing out: the next person in this tab reads none of it. */
export function forgetUnsent() {
  unkept.clear();
  try {
    for (const key of Object.keys(sessionStorage))
      if (key.startsWith(PREFIX)) sessionStorage.removeItem(key);
  } catch {
    // no storage, so nothing in it
  }
}

/** `person` is signed in: what anyone else typed in this tab is forgotten. */
export function claimUnsent(person: string) {
  try {
    if (sessionStorage.getItem(OWNER) === person) return;
    forgetUnsent();
    sessionStorage.setItem(OWNER, person);
  } catch {
    // no storage: what is typed goes with the page
  }
}

function follow(onChange: () => void): () => void {
  followers.add(onChange);
  return () => followers.delete(onChange);
}

/** The opened chat's text in the composer, `first` until the person changes it, and its setter: `first` again forgets it. */
export function useUnsent(first = ""): [string, (text: string) => void] {
  const chat = useContext(UnsentChatContext);
  const [own, setOwn] = useState<string>();
  const kept = useSyncExternalStore(follow, () => (chat === undefined ? undefined : read(chat)));
  const set = (text: string) => {
    const changed = text === first ? undefined : text;
    if (chat === undefined) setOwn(changed);
    else write(chat, changed);
  };
  return [(chat === undefined ? own : kept) ?? first, set];
}
