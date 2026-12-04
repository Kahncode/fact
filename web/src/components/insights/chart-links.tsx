import type { CSSProperties, ReactNode } from "react";

import { DrillLink } from "@/components/insights/drill-link";
import type { DrillTarget } from "@/lib/drill";
import { cn } from "@/lib/utils";

// The links of a clickable chart (docs/spec/11-ui-and-notifications.md, Insights navigation, drill-down and numbers):
// a bar's segment or a day's column opens that day's runs, its legend entry the whole window's. Each is a real link
// laid over the chart's image, outside it, so it takes the pointer, Tab, a focus ring and Enter as any link does.

/** Where a trend chart's days and legend entries link (`trend-frame.tsx`). */
export interface TrendDrill {
  /** The runs of a day, or (without one) of the window. */
  to: (day?: string) => DrillTarget;
  /** What a click on a day opens, in its tooltip and its link's name: "slowest runs first". */
  hint: string;
}

const RING = "focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

/** A transparent link over one mark of the plot, placed by the chart; pointing at it or focusing it shows its day. */
export function MarkLink({
  drill,
  label,
  style,
  onPoint,
}: {
  drill: DrillTarget;
  /** What it opens, for assistive technology: "Nov 27, Failed: 3 runs". */
  label: string;
  style: CSSProperties;
  onPoint: () => void;
}) {
  return (
    <DrillLink
      {...drill}
      aria-label={label}
      style={style}
      onMouseEnter={onPoint}
      onFocus={onPoint}
      className={cn("absolute cursor-pointer rounded-xs hover:bg-foreground/10", RING)}
    />
  );
}

/** A legend entry as a link to the window's runs it names. */
export function LegendLink({ drill, children }: { drill: DrillTarget; children: ReactNode }) {
  return (
    <DrillLink
      {...drill}
      title="Open these runs"
      className={cn("-mx-1 flex items-center gap-1.5 rounded-xs px-1", RING)}
    >
      {children}
    </DrillLink>
  );
}

/** The tooltip's last line on a clickable chart: what a click opens. */
export function ClickHint({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}
