import {
  NOTIFICATION_TYPE_FILTERS,
  type InboxSort,
  type NotificationTypeFilter,
} from "@/components/inbox/model";
import { SideNav } from "@/components/ui/side-nav";

export type NotificationTypeChoice = NotificationTypeFilter | "all";

/**
 * The inbox's controls (docs/spec/ui-inbox.md, Inbox), in the left sidebar of a project's Inbox and of Home's: Show
 * (All, then each filter of what asks you something, its icon and how many rows it holds), Sort by, and Include (the
 * Resolved switch, which adds the resolved items below the open ones).
 */
export function InboxSideNav({
  value,
  counts,
  onChange,
  sort,
  onSort,
  resolved,
  onResolved,
  className,
}: {
  value: NotificationTypeChoice;
  /** How many rows each filter holds; undefined until they are read. */
  counts: Record<NotificationTypeChoice, number> | undefined;
  onChange: (value: NotificationTypeChoice) => void;
  sort: InboxSort;
  onSort: (sort: InboxSort) => void;
  resolved: boolean;
  onResolved: (on: boolean) => void;
  className?: string;
}) {
  const shown = (count: number | undefined) => (count === undefined ? "–" : String(count));
  const sorts: { id: InboxSort; label: string }[] = [
    { id: "priority", label: "Priority" },
    { id: "newest", label: "Newest" },
  ];
  return (
    <SideNav
      label="Inbox"
      className={className}
      groups={[
        {
          title: "Show",
          items: [
            {
              label: "All",
              icon: "inbox",
              count: shown(counts?.all),
              current: value === "all",
              onSelect: () => {
                onChange("all");
              },
            },
            ...(Object.keys(NOTIFICATION_TYPE_FILTERS) as NotificationTypeFilter[]).map((id) => ({
              label: NOTIFICATION_TYPE_FILTERS[id].label,
              icon: NOTIFICATION_TYPE_FILTERS[id].icon,
              count: shown(counts?.[id]),
              current: value === id,
              onSelect: () => {
                onChange(id);
              },
            })),
          ],
        },
        {
          title: "Sort by",
          items: sorts.map(({ id, label }) => ({
            label,
            current: sort === id,
            onSelect: () => {
              onSort(id);
            },
          })),
        },
        {
          title: "Include",
          items: [{ label: "Resolved", checked: resolved, onCheckedChange: onResolved }],
        },
      ]}
    />
  );
}
