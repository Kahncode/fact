import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// A headline number (docs/web/design/DESIGN.md, Components: StatTile): its label (Label style), its value (Stat
// style), a note under it (Small; `change` colours a rise or a fall). A card of its own, named by its label.

export function StatTile({
  label,
  value,
  note,
  change,
  as = "div",
  className,
}: {
  label: ReactNode;
  value: ReactNode;
  note?: ReactNode;
  /** The note says a change for the better or the worse. */
  change?: "up" | "down" | undefined;
  /** `dl` inside a definition list: the label is its `dt`, the value its `dd`. */
  as?: "div" | "dl";
  className?: string;
}) {
  const box = cn("flex flex-col gap-1 rounded-md border bg-card px-3 py-2", className);
  const noteClass = cn(
    "text-xs text-muted-foreground",
    change === "up" && "text-status-passed",
    change === "down" && "text-status-failed",
  );
  if (as === "dl") {
    return (
      <div className={box}>
        <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
        <dd className="font-mono text-2xl font-bold">{value}</dd>
        {note && <dd className={noteClass}>{note}</dd>}
      </div>
    );
  }
  return (
    <div role="group" aria-label={typeof label === "string" ? label : undefined} className={box}>
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="font-mono text-2xl font-bold">{value}</span>
      {note && <span className={noteClass}>{note}</span>}
    </div>
  );
}
