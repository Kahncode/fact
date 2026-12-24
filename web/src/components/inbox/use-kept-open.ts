import { useRouterState } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

import type { Notification } from "@/components/inbox/model";

interface KeptOpen {
  /** The list's rows, each its newest item. */
  order: readonly Notification[];
  loaded: boolean;
  narrow: boolean;
  selected: number | undefined;
  /** The selection shows nothing: resolved, or outside the chosen filter. */
  hidden: boolean;
  /** It shows nothing because it resolved: it was answered. */
  resolved: boolean;
  /** Whether the list shows the item, and the one to open once it is answered. */
  shown: (id: number) => boolean;
  next: (id: number) => number | undefined;
  onSelect: (id: number | undefined) => void;
}

/**
 * What opens by itself. An item answered (whichever card did it) opens the one that followed it. Else, on a wide
 * window, the first item opens while none shows (nothing selected, or the selection filtered out), so the pane beside
 * the list is never empty while the list is not; on a narrow one nothing does, and the list shows. Never while a
 * navigation is under way: the person is leaving, and opening an item would pull them back.
 */
export function useKeptOpen(props: KeptOpen) {
  const { order, loaded, narrow, selected, hidden, resolved, shown, next, onSelect } = props;
  // the item that follows the open one, kept for when the answer takes that one out of the list
  const following = useRef<{ id: number; next: number | undefined }>(undefined);
  const first = order[0]?.id;
  const navigating = useRouterState({ select: (state) => state.status === "pending" });
  useEffect(() => {
    if (selected !== undefined && shown(selected)) {
      following.current = { id: selected, next: next(selected) };
    }
  }, [selected, shown, next]);
  useEffect(() => {
    if (!loaded || navigating || (selected !== undefined && !hidden)) return;
    const after = following.current;
    const answered =
      resolved && after?.id === selected && after?.next !== undefined && shown(after.next)
        ? after.next
        : undefined;
    const target = answered ?? (narrow ? undefined : first);
    if (target !== selected) onSelect(target);
  }, [loaded, navigating, narrow, hidden, resolved, selected, first, shown, onSelect]);
}
