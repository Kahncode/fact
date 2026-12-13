import { type ReactNode, useEffect, useRef } from "react";

// How a transcript's row or call shows that the error stepper or a search moved to it (`transcript-items.tsx`).

/** A row or call moved to: by the error stepper (`error`, for a moment) or a search (`match`, while it is current).
 * Each move is a new object, so moving to the same place again brings it back into view. */
export interface Highlight {
  tone: "error" | "match";
}

export const HIGHLIGHT = {
  error: "ring-2 ring-status-failed/60 bg-status-failed/10",
  match: "ring-2 ring-status-waiting",
} as const;

/** The moves already brought into view: a row the list unmounts and mounts again (scrolled out of its overscan and
 * back, or its pane shown again) keeps its highlight, and must not pull the view back to it. */
const scrolled = new WeakSet<Highlight>();

/** Brings the element to the middle of its pane once per move that highlights it. */
export function useScrollIntoView<T extends HTMLElement>(highlight: Highlight | undefined) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!highlight || !element || scrolled.has(highlight)) return;
    scrolled.add(highlight);
    // jsdom has no scrolling
    if (typeof element.scrollIntoView === "function") element.scrollIntoView({ block: "center" });
  }, [highlight]);
  return ref;
}

/** A search's matches marked in `text`, or the text alone without a search. */
export type Mark = ((text: string) => ReactNode) | undefined;
