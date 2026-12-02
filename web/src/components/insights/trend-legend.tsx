import type { ReactNode } from "react";

import { LegendLink } from "@/components/insights/chart-links";
import type { DrillTarget } from "@/lib/drill";
import { cn } from "@/lib/utils";

// A trend chart's headline figures and its legend (`trend-frame.tsx`); on a clickable chart, the legend entries marked
// `drill` link to the window's runs.

export interface Figure {
  label: string;
  value: ReactNode;
  note?: string;
}

export interface LegendEntry {
  label: string;
  mark: "bar" | "area" | "line" | "ring";
  color: string; // a `bg-*` class for bar and area, `border-*` for line and ring
  /** On a clickable chart, the entry links to the window's runs (the series a day's column opens). */
  drill?: boolean;
}

export function Figures({ title, figures }: { title: string; figures: readonly Figure[] }) {
  return (
    <dl aria-label={`${title} figures`} className="flex flex-wrap gap-x-6 gap-y-2">
      {figures.map((figure) => (
        <div key={figure.label} className="flex flex-col">
          <dd className="font-mono text-lg font-bold tabular-nums">
            {figure.value}
            {figure.note && (
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                {figure.note}
              </span>
            )}
          </dd>
          <dt className="order-last text-xs text-muted-foreground">{figure.label}</dt>
        </div>
      ))}
    </dl>
  );
}

const MARKS: Record<LegendEntry["mark"], string> = {
  bar: "size-2.5 rounded-xs",
  area: "size-2.5 rounded-xs opacity-40",
  line: "h-0 w-3.5 border-t-2",
  ring: "size-2.5 rounded-xs border-2",
};

export function Legend({
  title,
  entries,
  drill,
}: {
  title: string;
  entries: readonly LegendEntry[];
  /** The window's runs, for the entries marked `drill`. */
  drill: DrillTarget | undefined;
}) {
  return (
    <ul aria-label={`${title} legend`} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {entries.map((entry) => {
        const shown = (
          <>
            <span aria-hidden="true" className={cn(MARKS[entry.mark], entry.color)} />
            {entry.label}
          </>
        );
        return (
          <li key={entry.label} className="flex items-center gap-1.5">
            {drill && entry.drill ? <LegendLink drill={drill}>{shown}</LegendLink> : shown}
          </li>
        );
      })}
    </ul>
  );
}
