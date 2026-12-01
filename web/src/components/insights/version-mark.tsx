import type { KeyboardEvent } from "react";

import type { Columns } from "@/lib/trend-chart";
import { cn } from "@/lib/utils";
import type { VersionLine } from "@/lib/workflow-versions";

// A version line on a per-day chart (docs/spec/11-ui-and-notifications.md, Workflow dashboard): dashed, on the day the
// version first ran, labelled `v<n>` above the plot; a click on it (or Enter, Space) picks that version.

export function VersionMark({
  line,
  at,
  top,
  base,
  picked,
  onPick,
}: {
  line: VersionLine;
  at: Columns;
  top: number; // the plot's top and its baseline
  base: number;
  picked: boolean;
  onPick: ((version: number) => void) | undefined;
}) {
  const x = at.cx(line.index);
  const pick = () => onPick?.(line.number);
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    pick();
  };
  return (
    <g
      {...(onPick && {
        role: "button",
        tabIndex: 0,
        "aria-label": `Pick v${String(line.number)}`,
        onClick: pick,
        onKeyDown,
        className: "cursor-pointer focus-visible:outline-none [&:focus-visible>text]:underline",
      })}
    >
      <line
        x1={x}
        x2={x}
        y1={top - 4}
        y2={base}
        strokeDasharray="4 3"
        className={picked ? "stroke-foreground" : "stroke-muted-foreground"}
        strokeWidth={picked ? 1.5 : 1}
      />
      <text
        x={x}
        y={top - 8}
        textAnchor="middle"
        className={cn(
          "font-mono text-[11px]",
          picked ? "fill-foreground font-bold" : "fill-muted-foreground",
        )}
      >
        v{line.number}
      </text>
      {/* wider than the dashed line, so it is easy to hit */}
      {onPick && <rect x={x - 8} y={0} width={16} height={base} fill="transparent" />}
    </g>
  );
}
