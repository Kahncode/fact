import { observeElementRect, useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "@/lib/utils";

// A scrolling list that renders only the rows in view, so a large log or transcript stays smooth. Rows are measured
// as they render (folded rows grow when opened). With `follow` on it keeps the last row in view as rows arrive;
// scrolling up turns it off, scrolling back to the bottom on again.

const AT_BOTTOM_PX = 8;

type Observe = typeof observeElementRect<HTMLDivElement>;

// Before layout (or without any, as in tests) the element measures 0: lay out a screenful meanwhile.
const observe: Observe = (instance, cb) =>
  observeElementRect(instance, (rect) => {
    cb(rect.height > 0 ? rect : { width: rect.width, height: window.innerHeight });
  });

export function VirtualList({
  count,
  estimate,
  renderRow,
  label,
  follow,
  onFollowChange,
  scrollTo,
  scrollKey,
  className,
}: {
  count: number;
  estimate: number;
  renderRow: (index: number) => ReactNode;
  label: string;
  follow: boolean;
  onFollowChange?: (follow: boolean) => void;
  /** A row to bring into view, such as a search match. */
  scrollTo?: number | undefined;
  /** Changes to bring `scrollTo` into view again, the same row moved to twice. */
  scrollKey?: unknown;
  className?: string;
}) {
  const parent = useRef<HTMLDivElement>(null);
  // The list is not memoized by the React Compiler (the virtualizer's functions change as it scrolls), as intended.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer<HTMLDivElement, HTMLDivElement>({
    count,
    getScrollElement: () => parent.current,
    estimateSize: () => estimate,
    observeElementRect: observe,
    overscan: 12,
  });

  useEffect(() => {
    if (follow && count > 0) virtualizer.scrollToIndex(count - 1, { align: "end" });
  }, [follow, count, virtualizer]);

  useEffect(() => {
    if (scrollTo !== undefined) virtualizer.scrollToIndex(scrollTo, { align: "center" });
  }, [scrollTo, scrollKey, virtualizer]);

  const onScroll = () => {
    const element = parent.current;
    if (!element || !onFollowChange) return;
    const bottom = element.scrollHeight - element.scrollTop - element.clientHeight <= AT_BOTTOM_PX;
    if (bottom !== follow) onFollowChange(bottom);
  };

  return (
    <div
      ref={parent}
      role="list"
      aria-label={label}
      onScroll={onScroll}
      className={cn("overflow-auto", className)}
    >
      <div className="relative w-full" style={{ height: virtualizer.getTotalSize() }}>
        {virtualizer.getVirtualItems().map((item) => (
          <div
            key={item.key}
            role="listitem"
            data-index={item.index}
            ref={virtualizer.measureElement}
            className="absolute top-0 left-0 w-full"
            style={{ transform: `translateY(${String(item.start)}px)` }}
          >
            {renderRow(item.index)}
          </div>
        ))}
      </div>
    </div>
  );
}
