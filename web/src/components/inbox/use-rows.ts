import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { notificationsQuery, type NotificationQuery } from "@/api/queries";
import type { NotificationTypeChoice } from "@/components/inbox/inbox-filters";
import {
  groupRows,
  NOTIFICATION_TYPE_FILTERS,
  sortRows,
  type InboxRow,
  type InboxSort,
  type NotificationTypeFilter,
} from "@/components/inbox/model";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";

/** Whether the row is addressed to the factory, not a project: shown only in Home's inbox, under Factory. */
export function isFactory(row: InboxRow): boolean {
  return row.items[0]?.project_id == null;
}

/** Whether the row's newest item is one the chosen filter shows. */
function ofNotificationType(row: InboxRow, notificationType: NotificationTypeChoice): boolean {
  if (notificationType === "all") return true;
  const [item] = row.items;
  return item !== undefined && NOTIFICATION_TYPE_FILTERS[notificationType].matches(item);
}

function countNotificationTypes(rows: readonly InboxRow[]): Record<NotificationTypeFilter, number> {
  const counts = Object.fromEntries(
    Object.keys(NOTIFICATION_TYPE_FILTERS).map((id) => [id, 0]),
  ) as Record<NotificationTypeFilter, number>;
  for (const id of Object.keys(NOTIFICATION_TYPE_FILTERS) as NotificationTypeFilter[]) {
    counts[id] = rows.filter((row) => ofNotificationType(row, id)).length;
  }
  return counts;
}

/**
 * The open rows, then (with Resolved) the resolved ones of tasks with nothing open, of the chosen notification type.
 */
export function useRows(
  scope: NotificationQuery,
  notificationType: NotificationTypeChoice,
  resolved: boolean,
  sort: InboxSort,
) {
  const project = scope.project ?? undefined;
  const list = useQuery(notificationsQuery({ ...scope, resolved: "false" }));
  const done = useQuery({
    ...notificationsQuery({ ...scope, resolved: "true" }),
    enabled: resolved,
  });
  const openRows = useMemo(() => groupRows(list.data ?? []), [list.data]);
  const doneRows = useMemo(() => {
    const open = new Set(openRows.map((row) => row.key));
    return groupRows(resolved ? (done.data ?? []) : []).filter((row) => !open.has(row.key));
  }, [openRows, done.data, resolved]);
  const listed = useMemo(
    () => [...(list.data ?? []), ...(resolved ? (done.data ?? []) : [])],
    [list.data, done.data, resolved],
  );
  const taskOf = useInboxTasks([...openRows, ...doneRows], project);
  const sorted = [
    ...sortRows(
      openRows.filter((row) => ofNotificationType(row, notificationType)),
      sort,
      taskOf,
    ),
    ...sortRows(
      doneRows.filter((row) => ofNotificationType(row, notificationType)),
      "newest",
      taskOf,
    ),
  ];
  // across projects, the factory's own items (no project: a factory or machine problem) lead, under Factory
  const rows = scope.project
    ? sorted
    : [...sorted.filter(isFactory), ...sorted.filter((row) => !isFactory(row))];
  const counts = list.data ? countNotificationTypes(openRows) : undefined;
  const total = list.data ? openRows.length : undefined;
  return {
    list,
    listed,
    rows,
    taskOf,
    counts,
    total,
    order: rows.flatMap((row) => row.items.slice(0, 1)),
  };
}
