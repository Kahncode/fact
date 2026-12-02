import { Icon } from "@/components/icons";
import {
  NOTIFICATION_TYPE_FILTERS,
  NOTIFICATION_TYPE_ICONS,
  type InboxSort,
  type NotificationTypeFilter,
} from "@/components/inbox/model";
import { FilterChip } from "@/components/ui/filter-chip";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";

// The inbox's controls (docs/spec/11-ui-and-notifications.md, Inbox): its notification type chips (All, then one per
// notification type of what asks you something, each with how many rows it holds), the Resolved switch that adds the
// resolved items below the open ones, and the sort.

export type NotificationTypeChoice = NotificationTypeFilter | "all";

/**
 * All, then a chip per notification type filter: its icon and its count (its name in its tooltip and accessible name).
 */
export function NotificationTypeChips({
  value,
  counts,
  total,
  onChange,
}: {
  value: NotificationTypeChoice;
  counts: Record<NotificationTypeFilter, number | undefined>;
  total: number | undefined;
  onChange: (value: NotificationTypeChoice) => void;
}) {
  const shown = (count: number | undefined) => (count === undefined ? "–" : String(count));
  return (
    <div role="group" aria-label="Notification type" className="flex flex-wrap items-center gap-1">
      <FilterChip
        pressed={value === "all"}
        aria-label={`All ${shown(total)}`}
        title={`All ${shown(total)}`}
        count={shown(total)}
        onClick={() => {
          onChange("all");
        }}
      >
        All
      </FilterChip>
      {(Object.keys(NOTIFICATION_TYPE_FILTERS) as NotificationTypeFilter[]).map((id) => (
        <FilterChip
          key={id}
          pressed={value === id}
          aria-label={`${NOTIFICATION_TYPE_FILTERS[id].label} ${shown(counts[id])}`}
          title={`${NOTIFICATION_TYPE_FILTERS[id].label} ${shown(counts[id])}`}
          count={shown(counts[id])}
          onClick={() => {
            onChange(id);
          }}
        >
          <Icon name={NOTIFICATION_TYPE_ICONS[id]?.icon ?? "info"} />
        </FilterChip>
      ))}
    </div>
  );
}

/** Adds the resolved items, dimmed, below the open ones. */
export function ResolvedSwitch({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <Switch
      checked={on}
      onChange={() => {
        onChange(!on);
      }}
      className="gap-2 text-xs text-ink-muted hover:text-ink"
    >
      Resolved
    </Switch>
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
    <Select
      variant="ghost"
      aria-label="Sort"
      value={sort}
      onChange={(event) => {
        onSort(event.target.value === "newest" ? "newest" : "priority");
      }}
    >
      <option value="priority">Priority</option>
      <option value="newest">Newest</option>
    </Select>
  );
}
