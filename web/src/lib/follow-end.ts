import { createContext, useCallback, useRef, type RefCallback } from "react";

// How a chat's conversation follows its end (docs/spec/ui-chats.md, Planning view): it opens there, and stays there
// while anything in it grows or its own height changes, until the person scrolls up; back at the end, it follows again.
// The sizes are observed, not the messages: an observer runs after layout and before paint, so the person never sees
// the top first, whatever grew (a streamed reply, a row, a picture, the composer).

const AT_END_PX = 8;

export interface FollowEnd {
  /** The scrolling element's, whose children hold all it scrolls. */
  ref: RefCallback<HTMLElement>;
  /** Go to the end and follow it, wherever the person had scrolled. */
  toEnd: () => void;
}

export function useFollowEnd(): FollowEnd {
  const scroller = useRef<HTMLElement>(null);
  const following = useRef(true);

  const ref = useCallback((element: HTMLElement | null) => {
    if (!element) return;
    scroller.current = element;
    following.current = true;
    let last = 0; // where it was scrolled: only going up from there stops following, never content that grew under it
    const follow = () => {
      if (!following.current) return;
      element.scrollTop = element.scrollHeight;
      last = element.scrollTop;
    };
    const onScroll = () => {
      const top = element.scrollTop;
      if (element.scrollHeight - top - element.clientHeight <= AT_END_PX) following.current = true;
      else if (top < last) following.current = false;
      last = top;
    };
    follow();
    const sizes = new ResizeObserver(follow);
    for (const each of [element, ...element.children]) sizes.observe(each);
    element.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      sizes.disconnect();
      element.removeEventListener("scroll", onScroll);
      scroller.current = null;
    };
  }, []);

  const toEnd = useCallback(() => {
    following.current = true;
    const element = scroller.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, []);

  return { ref, toEnd };
}

/** The open chat's `toEnd`, for its composer: sending goes to the end. */
export const ToEndContext = createContext<() => void>(() => undefined);
