import { useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// One line of a page banner (docs/design/components-product.md, Page banners), at every width: its text is cut with an
// ellipsis, its actions stay whole at the right. Pressing a cut text shows all of it in place, and pressing it again
// cuts it back; only then is it a button. A phone shows the first action alone, a second one with the whole line.

/** Whether the text does not fit its line, or the line hides an action until it shows whole; measured as it resizes. */
function useCut(whole: boolean) {
  const text = useRef<HTMLDivElement>(null);
  const second = useRef<HTMLSpanElement>(null);
  const [cut, setCut] = useState(false);
  const measure = () => {
    const element = text.current;
    if (!element || whole) return; // a whole line is never cut: what it was stays, so it can be cut back
    const hidden = second.current !== null && getComputedStyle(second.current).display === "none";
    setCut(hidden || element.scrollWidth > element.clientWidth);
  };
  const latest = useRef(measure);
  useLayoutEffect(() => {
    latest.current = measure;
    measure(); // after every render: the text may have changed at the same width
  });
  useLayoutEffect(() => {
    const observer = new ResizeObserver(() => {
      latest.current();
    });
    if (text.current) observer.observe(text.current);
    return () => {
      observer.disconnect();
    };
  }, []);
  return { text, second, cut };
}

export function BannerLine({
  icon,
  iconClassName,
  actions,
  second,
  end,
  className,
  children,
}: {
  icon: IconName | null;
  iconClassName?: string;
  /** Its action, whole at the right. */
  actions?: ReactNode;
  /** A second action, which a phone shows only with the whole line. */
  second?: ReactNode;
  /** What stays at the far right at every width ("+2 more"). */
  end?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const [whole, setWhole] = useState(false);
  const { text, second: secondAction, cut } = useCut(whole);
  const pressable = cut || whole;
  const press = (event: MouseEvent<HTMLDivElement>) => {
    // a link inside the text opens its page
    if (!(event.target as Element).closest("a")) setWhole(!whole);
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.target !== event.currentTarget || (event.key !== "Enter" && event.key !== " "))
      return;
    event.preventDefault();
    setWhole(!whole);
  };
  return (
    <div
      className={cn(
        "flex min-w-0 items-center gap-x-2.5 py-2",
        whole && "items-start max-sm:flex-wrap",
        className,
      )}
    >
      {icon !== null && (
        <Icon name={icon} className={cn("shrink-0", whole && "mt-2", iconClassName)} />
      )}
      <div
        ref={text}
        className={cn(
          "min-w-0 flex-1",
          whole ? "py-1.5 wrap-anywhere whitespace-pre-wrap" : "truncate",
          pressable &&
            "cursor-pointer outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
        )}
        {...(pressable && {
          role: "button",
          tabIndex: 0,
          "aria-expanded": whole,
          onClick: press,
          onKeyDown: key,
        })}
      >
        {children}
      </div>
      {[actions, second, end].some(Boolean) && (
        <div
          className={cn(
            "ml-auto flex shrink-0 items-center gap-2",
            whole && "max-sm:basis-full max-sm:flex-wrap",
          )}
        >
          {actions}
          {second && (
            <span
              ref={secondAction}
              className={cn("flex items-center gap-2", !whole && "max-sm:hidden")}
            >
              {second}
            </span>
          )}
          {end}
        </div>
      )}
    </div>
  );
}
