import { observeElementRect, useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

// A scrolling list that renders only the rows in view, so a large log or transcript stays smooth. Rows are measured
// as they render (folded rows grow when opened). It follows while the view is at the bottom: the last row stays in
// view as rows arrive. Scrolling up, or a jump to a row (`scrollTo`), stops following; reaching the bottom again
// follows again (docs/spec/11-ui-and-notifications.md, Step output). While it does not follow and there is more
// below, a button at the bottom says what arrived since (`↓ 6 new`, `↓ Latest` once nothing more can arrive) and
// brings the view back to the last row.

const AT_BOTTOM_PX = 8;

type Observe = typeof observeElementRect<HTMLDivElement>;

// The virtualizer measures the element's border box, and the rows start inside its padding: following to the last
// row would stop short of the bottom by the border and the padding, never at it, and stop following. Its content
// height lands the last row's end on the bottom. Before layout (or without any, as in tests) the element measures 0:
// lay out a screenful meanwhile.
const observe: Observe = (instance, cb) =>
  observeElementRect(instance, (rect) => {
    const element = instance.scrollElement;
    if (rect.height === 0 || !element) {
      cb({ width: rect.width, height: window.innerHeight });
      return;
    }
    const style = getComputedStyle(element);
    const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    cb({ width: rect.width, height: element.clientHeight - padding });
  });

export function VirtualList({
  count,
  estimate,
  renderRow,
  label,
  ended,
  scrollTo,
  scrollKey,
  className,
}: {
  count: number;
  estimate: number;
  renderRow: (index: number) => ReactNode;
  label: string;
  /** No more rows can arrive (the step ended): the list opens at its start and its button reads `↓ Latest`. */
  ended: boolean;
  /** A row to bring into view, such as a search match: moving there stops following. */
  scrollTo?: number | undefined;
  /** Changes to bring `scrollTo` into view again, the same row moved to twice. */
  scrollKey?: unknown;
  /** The scrolling element's classes. */
  className?: string;
}) {
  const parent = useRef<HTMLDivElement>(null);
  // The row count when following stopped; undefined while following. A live list opens following, unless it opens
  // at a row.
  const [stoppedAt, setStoppedAt] = useState<number | undefined>(
    !ended && scrollTo === undefined ? undefined : count,
  );
  const [jump, setJump] = useState({ scrollTo, scrollKey });
  if (jump.scrollTo !== scrollTo || jump.scrollKey !== scrollKey) {
    setJump({ scrollTo, scrollKey });
    if (scrollTo !== undefined) setStoppedAt(count);
  }
  const following = stoppedAt === undefined;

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
    if (following && count > 0) virtualizer.scrollToIndex(count - 1, { align: "end" });
  }, [following, count, virtualizer]);

  useEffect(() => {
    if (scrollTo !== undefined) virtualizer.scrollToIndex(scrollTo, { align: "center" });
  }, [scrollTo, scrollKey, virtualizer]);

  const onScroll = () => {
    const element = parent.current;
    if (!element) return;
    const bottom = element.scrollHeight - element.scrollTop - element.clientHeight <= AT_BOTTOM_PX;
    // from the current state: a scroll can follow another before the list renders again
    setStoppedAt((stopped) => (bottom ? undefined : (stopped ?? count)));
  };

  // nothing to bring into view when every row fits
  const more = virtualizer.getTotalSize() > (virtualizer.scrollRect?.height ?? 0);
  const arrived = stoppedAt === undefined ? 0 : count - stoppedAt;

  return (
    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col self-stretch">
      <div
        ref={parent}
        role="list"
        aria-label={label}
        onScroll={onScroll}
        className={cn("min-h-0 flex-1 overflow-auto", className)}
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
      {!following && more && (
        <Button
          size="sm"
          className="absolute bottom-3 left-1/2 h-7 -translate-x-1/2 gap-1 px-3 text-xs shadow-popover"
          onClick={() => {
            setStoppedAt(undefined);
          }}
        >
          <Icon name="latest" />
          {!ended && arrived > 0 ? `${String(arrived)} new` : "Latest"}
        </Button>
      )}
    </div>
  );
}
