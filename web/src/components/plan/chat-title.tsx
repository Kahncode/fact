import { useLayoutEffect, useRef, useState } from "react";

import { Heading } from "@/components/ui/heading";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

/** The chat's title on one line, so a long one leaves the room to the conversation; whole in a tooltip once cut. */
export function ChatTitle({ title }: { title: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [cut, setCut] = useState(false);
  useLayoutEffect(() => {
    const element = heading.current;
    if (!element) return;
    const measure = () => {
      const text = element.firstElementChild ?? element;
      setCut(text.scrollWidth > text.clientWidth);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [title]);
  return (
    <Heading ref={heading} level="page" className="min-w-0">
      {cut ? (
        <Tooltip content={title} side="bottom" align="start" className="max-w-lg wrap-anywhere">
          <TooltipTarget className="block truncate">{title}</TooltipTarget>
        </Tooltip>
      ) : (
        <span className="block truncate">{title}</span>
      )}
    </Heading>
  );
}
