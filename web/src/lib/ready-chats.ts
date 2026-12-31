import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { readyChatsQuery, type ReadyChat } from "@/api/device-queries";
import { useShownChat } from "@/lib/in-view";
import { hidden } from "@/lib/stale-queries";

// The chats that wait on this person, and the cards of those whose reply came while they use fact here
// (docs/spec/notifications.md, While fact is in front). The API says which chats, and whether a card shows in this
// browser or their devices are notified; the page keeps which replies it has seen.

/** The chats that wait on the person; undefined until read, and for whoever is no person of fact's. */
export function useReadyChats(enabled: boolean): ReadyChat[] | undefined {
  return useQuery({ ...readyChatsQuery, enabled }).data;
}

/** When this tab last came in view: a reply from before it is no news, a device was told of it. */
function useShownSince() {
  const since = useRef(0);
  useEffect(() => {
    since.current = Date.now();
    const onVisibility = () => {
      if (!hidden()) since.current = Date.now();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
  return since;
}

/** The cards to show, one per chat, a newer reply in its place; `dismiss` takes one away. */
export function useReadyCards(chats: readonly ReadyChat[]) {
  const [cards, setCards] = useState<readonly ReadyChat[]>([]);
  const met = useRef(new Set<number>()); // the replies looked at, shown or not
  const since = useShownSince();
  const shown = useShownChat();
  useEffect(() => {
    const now = Date.now();
    const fresh = chats.filter(
      (chat) =>
        !met.current.has(chat.message_id) &&
        chat.card &&
        chat.run_id !== shown &&
        now - chat.said_s_ago * 1000 >= since.current,
    );
    for (const chat of chats) met.current.add(chat.message_id);
    setCards((before) => {
      const kept = before
        .filter((card) => card.run_id !== shown)
        .map((card) => fresh.find((chat) => chat.run_id === card.run_id) ?? card);
      const added = fresh.filter((chat) => !kept.includes(chat));
      return [...kept, ...added];
    });
  }, [chats, shown, since]);
  const dismiss = (runId: string) => {
    setCards((before) => before.filter((card) => card.run_id !== runId));
  };
  return { cards, dismiss };
}
