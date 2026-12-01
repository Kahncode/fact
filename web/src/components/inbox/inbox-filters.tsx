import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import {
  KIND_FILTERS,
  KIND_ICONS,
  type InboxSort,
  type KindFilter,
} from "@/components/inbox/model";
import { cn } from "@/lib/utils";

// The inbox's controls (docs/spec/11-ui-and-notifications.md, Inbox): its kind chips (All, then one per kind of what
// asks you something, each with how many rows it holds), the Resolved switch that adds the resolved items below the
// open ones, and the sort.

export type KindChoice = KindFilter | "all";

const CHIP =
  "inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

function Chip({
  active,
  name,
  onClick,
  children,
}: {
  active: boolean;
  name: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      aria-label={name}
      title={name}
      onClick={onClick}
      className={cn(
        CHIP,
        active
          ? "border-sage bg-sage-soft text-ink"
          : "bg-card text-ink-muted hover:bg-accent hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

/** All, then a chip per kind filter: its icon and its count (its name in its tooltip and accessible name). */
export function KindChips({
  value,
  counts,
  total,
  onChange,
}: {
  value: KindChoice;
  counts: Record<KindFilter, number | undefined>;
  total: number | undefined;
  onChange: (value: KindChoice) => void;
}) {
  const shown = (count: number | undefined) => (count === undefined ? "–" : String(count));
  return (
    <div role="group" aria-label="Kind" className="flex flex-wrap items-center gap-1">
      <Chip
        active={value === "all"}
        name={`All ${shown(total)}`}
        onClick={() => {
          onChange("all");
        }}
      >
        All <span className="font-mono">{shown(total)}</span>
      </Chip>
      {(Object.keys(KIND_FILTERS) as KindFilter[]).map((id) => (
        <Chip
          key={id}
          active={value === id}
          name={`${KIND_FILTERS[id].label} ${shown(counts[id])}`}
          onClick={() => {
            onChange(id);
          }}
        >
          <Icon name={KIND_ICONS[id]?.icon ?? "info"} className="size-3.5" />
          <span className="font-mono">{shown(counts[id])}</span>
        </Chip>
      ))}
    </div>
  );
}

/** Adds the resolved items, dimmed, below the open ones. */
export function ResolvedSwitch({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={() => {
        onChange(!on);
      }}
      className="inline-flex items-center gap-2 rounded-md px-1 text-xs text-ink-muted hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <span
        aria-hidden="true"
        className={cn(
          "relative h-4 w-7 rounded-full transition-colors",
          on ? "bg-sage" : "bg-line",
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 size-3 rounded-full bg-white transition-[left]",
            on ? "left-3.5" : "left-0.5",
          )}
        />
      </span>
      Resolved
    </button>
  );
}

export function SortControl({
  sort,
  onSort,
}: {
  sort: InboxSort;
  onSort: (sort: InboxSort) => void;
}) {
  return (
    <select
      aria-label="Sort"
      value={sort}
      onChange={(event) => {
        onSort(event.target.value === "newest" ? "newest" : "priority");
      }}
      className="field-sizing-content h-7 rounded-md border-0 bg-transparent pr-1 pl-2 text-xs text-ink-muted hover:bg-accent hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <option value="priority">Priority</option>
      <option value="newest">Newest</option>
    </select>
  );
}
