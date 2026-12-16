import { useLayoutEffect, useRef, useState } from "react";

const MARGIN_PX = 16;
const MIN_PX = 240;

/**
 * The height that takes an element from where it stands down to the window's bottom (less `margin`), kept current as
 * the window resizes, the page scrolls or what is above it changes: a pane that fills the height and scrolls inside itself, never cropped.
 */
export function useFillHeight<T extends HTMLElement>(margin = MARGIN_PX) {
  const ref = useRef<T>(null);
  const [height, setHeight] = useState<number>();
  useLayoutEffect(() => {
    const fit = () => {
      const top = ref.current?.getBoundingClientRect().top;
      if (top === undefined) return;
      setHeight(Math.max(window.innerHeight - Math.max(top, margin) - margin, MIN_PX));
    };
    fit();
    // what loads above it (a banner, the list) moves it down without a resize or a scroll: watch the page's size too
    const page = new ResizeObserver(fit);
    page.observe(document.body);
    window.addEventListener("resize", fit);
    window.addEventListener("scroll", fit, { passive: true });
    return () => {
      page.disconnect();
      window.removeEventListener("resize", fit);
      window.removeEventListener("scroll", fit);
    };
  }, [margin]);
  return [ref, height] as const;
}
