import { useRouterState } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

import { placeOf } from "@/api/inbox-queries";
import type { Rows } from "@/components/inbox/use-rows";
import type { InboxControls } from "@/lib/inbox-search";

interface KeptOpen {
  found: Rows;
  controls: InboxControls;
  narrow: boolean;
  selected: number | undefined;
  /** The selection shows nothing: resolved, or outside the chosen filter. */
  hidden: boolean;
  /** It shows nothing because it resolved: it was answered. */
  resolved: boolean;
  /** The search was typed with nothing open: nothing opens by itself. */
  typed: boolean;
  onSelect: (id: number | undefined) => void;
}

/** Where the open item stood in the list, kept for when the answer takes it out. */
interface Place {
  id: number;
  at: number;
  /** The item that followed it, or the one before when it was the last of all. */
  next: number | undefined;
  /** It was the last one loaded, with more to load: the row that takes its place follows it. */
  more: boolean;
  controls: InboxControls;
}

/**
 * What opens by itself. An item answered (whichever card did it) opens the one that followed it. Else, on a wide
 * window, the first item opens while none shows (nothing selected, or the selection filtered out), so the pane beside
 * the list is never empty while the list is not; on a narrow one nothing does, and the list shows. Typing a search
 * opens nothing: opening news resolves it, unread. Never while a navigation is under way: the person is leaving, and
 * opening an item would pull them back.
 */
export function useKeptOpen(props: KeptOpen) {
  const { found, controls, narrow, selected, hidden, resolved, typed, onSelect } = props;
  const { rows, loaded, pages } = found;
  const { hasNextPage } = pages;
  const place = useRef<Place>(undefined);
  const navigating = useRouterState({ select: (state) => state.status === "pending" });
  useEffect(() => {
    const at = placeOf(rows, selected);
    if (selected === undefined || at === -1) return;
    const after = rows[at + 1];
    const more = !after && hasNextPage;
    const next = after ?? (narrow || more ? undefined : rows[at - 1]);
    place.current = { id: selected, at, next: next?.item.id, more, controls };
  }, [selected, rows, hasNextPage, narrow, controls]);
  useEffect(() => {
    if (!loaded || navigating || (selected !== undefined && !hidden)) return;
    const was = resolved && place.current?.id === selected ? place.current : undefined;
    const follows =
      was?.more && was.controls === controls ? rows[was.at] : rows[placeOf(rows, was?.next)];
    const first = narrow || typed ? undefined : rows[0];
    const target = (follows ?? first)?.item.id;
    if (target !== selected) onSelect(target);
  }, [loaded, navigating, narrow, hidden, resolved, typed, selected, rows, controls, onSelect]);
}
