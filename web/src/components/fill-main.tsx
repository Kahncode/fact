import type { CSSProperties, ReactNode } from "react";

import { useFillHeight } from "@/lib/use-fill-height";
import { cn } from "@/lib/utils";

/**
 * A page that takes the whole window under the header, its panes side by side from `lg`: each pane is as tall as the
 * page (`lg:h-(--fill)`) and scrolls on its own. Below `lg` it shows one pane: a list scrolls with the page, and one
 * that `fillsNarrow` (an open chat) takes the window's height, above the phone's keyboard, the page never scrolling.
 */
export function FillMain({
  fillsNarrow = false,
  children,
}: {
  fillsNarrow?: boolean;
  children: ReactNode;
}) {
  const [ref, height] = useFillHeight<HTMLElement>(0);
  const style = height === undefined ? undefined : { "--fill": `${String(height)}px` };
  return (
    <main
      ref={ref}
      style={style as CSSProperties | undefined}
      className={cn(
        "flex w-full flex-col lg:h-(--fill) lg:flex-row",
        fillsNarrow && "max-lg:h-(--fill)",
      )}
    >
      {children}
    </main>
  );
}
