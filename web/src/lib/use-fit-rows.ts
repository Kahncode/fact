import { useCallback, useState } from "react";

/**
 * How many whole rows of a list fit in the box around it, never fewer than `least`. The box (`boxRef`) takes the
 * height its neighbours leave it and holds the list alone; `minHeight` keeps the first `least` rows in it, so rows past
 * them never make the page taller. Every row is laid out, those past `shown` with `visibility: hidden`, so each is
 * measured at its own height and showing one moves nothing.
 */
export function useFitRows(least: number) {
  const [fit, setFit] = useState<{ shown: number; minHeight: number | undefined }>({
    shown: least,
    minHeight: undefined,
  });
  const boxRef = useCallback(
    (box: HTMLElement | null) => {
      const list = box?.firstElementChild;
      if (!box || !list) return;
      const observer = new ResizeObserver(() => {
        const top = list.getBoundingClientRect().top;
        const bottoms = [...list.children].map((row) => row.getBoundingClientRect().bottom - top);
        const minHeight = bottoms[Math.min(least, bottoms.length) - 1] ?? 0;
        const height = Math.max(minHeight, box.getBoundingClientRect().height);
        const whole = bottoms.filter((bottom) => bottom <= height + 0.5).length;
        const shown = Math.max(least, whole);
        setFit((last) =>
          last.shown === shown && last.minHeight === minHeight ? last : { shown, minHeight },
        );
      });
      observer.observe(box);
      observer.observe(list);
      return () => {
        observer.disconnect();
      };
    },
    [least],
  );
  return { boxRef, ...fit };
}
