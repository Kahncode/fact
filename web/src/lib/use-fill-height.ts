import { useLayoutEffect, useRef, useState } from "react";

const MARGIN_PX = 16;
const MIN_PX = 240;

/**
 * Where the visible window ends: above a phone's open keyboard, which covers the page without resizing it on iOS (the
 * visual viewport shrinks, and may pan). A pinch zoom shrinks that viewport too, and changes no layout.
 */
function visibleBottom(): number {
  const visual = window.visualViewport;
  if (visual?.scale !== 1) return window.innerHeight;
  return Math.min(window.innerHeight, visual.offsetTop + visual.height);
}

/**
 * Calls `moved` when what stands above `element` appears, goes or changes size, up to the page itself. The page's own
 * size does not tell: it stays the window's while its content is shorter, as under a phone's open keyboard.
 */
function watchAbove(element: Element, moved: () => void): () => void {
  const sizes = new ResizeObserver(moved);
  const siblings = new MutationObserver(() => {
    sizes.disconnect();
    observeSizes();
    moved();
  });
  const observeSizes = () => {
    sizes.observe(document.body);
    for (let at: Element | null = element; at && at !== document.body; at = at.parentElement) {
      let above = at.previousElementSibling;
      for (; above; above = above.previousElementSibling) sizes.observe(above);
    }
  };
  observeSizes();
  for (let at = element.parentElement; at; at = at.parentElement) {
    siblings.observe(at, { childList: true });
    if (at === document.body) break;
  }
  return () => {
    sizes.disconnect();
    siblings.disconnect();
  };
}

/**
 * The height that takes an element from where it stands down to the window's bottom (less `margin`), kept current as
 * the window resizes, a phone's keyboard opens, the page scrolls or what is above it changes: a pane that fills the height and scrolls inside itself, never cropped.
 */
export function useFillHeight<T extends HTMLElement>(margin = MARGIN_PX) {
  const ref = useRef<T>(null);
  const [height, setHeight] = useState<number>();
  useLayoutEffect(() => {
    const fit = () => {
      const top = ref.current?.getBoundingClientRect().top;
      if (top === undefined) return;
      setHeight(Math.max(visibleBottom() - Math.max(top, margin) - margin, MIN_PX));
    };
    fit();
    // what loads above it (a banner, the list) moves it down without a resize or a scroll
    const unwatch = ref.current ? watchAbove(ref.current, fit) : undefined;
    window.addEventListener("resize", fit);
    window.addEventListener("scroll", fit, { passive: true });
    window.visualViewport?.addEventListener("resize", fit);
    window.visualViewport?.addEventListener("scroll", fit);
    return () => {
      unwatch?.();
      window.removeEventListener("resize", fit);
      window.removeEventListener("scroll", fit);
      window.visualViewport?.removeEventListener("resize", fit);
      window.visualViewport?.removeEventListener("scroll", fit);
    };
  }, [margin]);
  return [ref, height] as const;
}
