import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// A headline number (docs/web/design/DESIGN.md, Components: StatTile): its label (Label style), its value (Stat
// style), a note under it (Small; `change` colours a rise or a fall). A card of its own, named by its label. Pages
// show tiles through `StatTiles` (`components/insights/stat-tiles`), never with classes of their own: it takes no
// `className`, so a tile looks the same wherever it is.

export function StatTile({
  label,
  name = typeof label === "string" ? label : undefined,
  value,
  note,
  change,
  as = "div",
  size = "default",
  linked = false,
}: {
  label: ReactNode;
  /** The group's accessible name, when the label is not plain text. */
  name?: string | undefined;
  value: ReactNode;
  note?: ReactNode;
  /** The note says a change for the better or the worse. */
  change?: "up" | "down" | undefined;
  /** `dl` inside a definition list: the label is its `dt`, the value its `dd`. */
  as?: "div" | "dl";
  /** `sm`: a smaller value (18 px), for tiles in a narrow panel; label and note keep their size. */
  size?: "default" | "sm";
  /** The tile is a link over its whole card (its value holds the stretched link): `sage-ink` border on hover, the focus ring around it. */
  linked?: boolean;
}) {
  const box = cn(
    "flex flex-col gap-1 rounded-md border bg-card px-3 py-2",
    linked &&
      "relative hover:border-sage-ink has-[a:focus-visible]:ring-[3px] has-[a:focus-visible]:ring-ring/50",
  );
  const noteClass = cn(
    "text-xs text-muted-foreground",
    change === "up" && "text-status-passed",
    change === "down" && "text-status-failed",
  );
  const valueClass = cn("font-mono font-bold", size === "sm" ? "text-lg" : "text-2xl");
  if (as === "dl") {
    return (
      <div className={box}>
        <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
        <dd className={valueClass}>{value}</dd>
        {note && <dd className={noteClass}>{note}</dd>}
      </div>
    );
  }
  return (
    <div role="group" aria-label={name} className={box}>
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className={valueClass}>{value}</span>
      {note && <span className={noteClass}>{note}</span>}
    </div>
  );
}
