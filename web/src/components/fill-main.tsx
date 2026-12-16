import type { CSSProperties, ReactNode } from "react";

import { useFillHeight } from "@/lib/use-fill-height";
import { cn } from "@/lib/utils";

/**
 * A page that takes the whole window under the header, its panes side by side from `lg`: each pane is as tall as the
 * page (`lg:h-(--fill)`) and scrolls on its own. Below `lg` the panes stack and the page scrolls.
 */
export function FillMain({
  className,
  children,
}: {
  className?: string | undefined;
  children: ReactNode;
}) {
  const [ref, height] = useFillHeight<HTMLElement>(0);
  const style = height === undefined ? undefined : { "--fill": `${String(height)}px` };
  return (
    <main
      ref={ref}
      style={style as CSSProperties | undefined}
      className={cn("flex w-full flex-col lg:h-(--fill) lg:flex-row", className)}
    >
      {children}
    </main>
  );
}
