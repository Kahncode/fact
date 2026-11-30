import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import {
  notificationCountQuery,
  notificationsQuery,
  projectsQuery,
  type NotificationQuery,
} from "@/api/queries";
import type { Decision } from "@/components/inbox/actions";
import { InboxRowView } from "@/components/inbox/inbox-row";
import { ItemPane } from "@/components/inbox/item-pane";
import {
  groupRows,
  sortRows,
  type InboxRow,
  type InboxSort,
  type Notification,
} from "@/components/inbox/model";
import { useInboxKeys } from "@/components/inbox/use-inbox-keys";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { useOpened } from "@/components/inbox/use-opened";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Segmented } from "@/components/ui/segmented";
import { usePageActions } from "@/lib/page-actions";

// The inbox (docs/spec/11-ui-and-notifications.md, Inbox), direction A: a quiet list beside the opened item. One view
// filtered by scope, a project's or every one: what needs you (every open item but the held tasks), the held tasks,
// and the history. One row per task, sorted by the task's priority or by time.

type FilterId = "needs" | "held" | "history";

const FILTERS: Record<FilterId, { label: string; query: NotificationQuery; empty: string }> = {
  needs: { label: "Needs you", query: { resolved: "false" }, empty: "Nothing needs you" },
  held: {
    label: "Held",
    query: { resolved: "false", kind: "task_held" },
    empty: "No task is held",
  },
  history: { label: "History", query: { resolved: "all" }, empty: "No notifications yet" },
};

export interface InboxProps {
  /** The project whose notifications to show; every project's when omitted. */
  project?: string | undefined;
  /** The opened item's id. */
  selected: number | undefined;
  onSelect: (id: number | undefined) => void;
}

/** Each filter's count: Needs you is every open item less the held ones, as its list shows. */
function useCounts(scope: NotificationQuery): Record<FilterId, number | undefined> {
  const open = useQuery(notificationCountQuery({ ...scope, ...FILTERS.needs.query })).data;
  const held = useQuery(notificationCountQuery({ ...scope, ...FILTERS.held.query })).data;
  return {
    needs: open === undefined || held === undefined ? undefined : open - held,
    held,
    history: undefined,
  };
}

function segments(counts: Record<FilterId, number | undefined>) {
  return (Object.keys(FILTERS) as FilterId[]).map((id) => ({
    id,
    label: FILTERS[id].label,
    count: id === "history" ? undefined : (counts[id] ?? "–"),
  }));
}

function SortControl({ sort, onSort }: { sort: InboxSort; onSort: (sort: InboxSort) => void }) {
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

/** The filter's notifications (Needs you leaves the held tasks to Held), one row per task, in the sort's order. */
function useRows(scope: NotificationQuery, filter: FilterId, sort: InboxSort) {
  const list = useQuery(notificationsQuery({ ...scope, ...FILTERS[filter].query }));
  const listed = useMemo(
    () => (list.data ?? []).filter((item) => filter !== "needs" || item.kind !== "task_held"),
    [list.data, filter],
  );
  const grouped = useMemo(() => groupRows(listed), [listed]);
  const taskOf = useInboxTasks(grouped);
  const rows = sortRows(grouped, sort, taskOf);
  return { list, listed, rows, taskOf, order: rows.flatMap((row) => row.items.slice(0, 1)) };
}

export function Inbox({ project, selected, onSelect }: InboxProps) {
  const [filter, setFilter] = useState<FilterId>("needs");
  const [sort, setSort] = useState<InboxSort>("priority");
  const scope: NotificationQuery = useMemo(() => (project ? { project } : {}), [project]);
  const { list, listed, rows, taskOf, order } = useRows(scope, filter, sort);
  const counts = useCounts(scope);
  const total = useQuery(notificationCountQuery({ ...scope, ...FILTERS[filter].query })).data;
  const [cursor, setCursor] = useState<number>();
  const item = useOpened(listed, selected, onSelect);
  const open = (each: Notification) => {
    setCursor(each.id);
    item.open(each);
  };
  useInboxKeys({ order, cursor, setCursor, open, decide: item.decide });
  useInboxPageActions(item);
  useOpenFirst(order, selected, onSelect);
  const projects = useQuery(projectsQuery);
  const projectName =
    project ?? projects.data?.find((known) => known.id === item.opened?.project_id)?.name;

  return (
    // The list and the opened item side by side at every width, in columns whose widths never follow what they hold:
    // switching filters, loading or an empty list moves nothing.
    <div className="grid w-full grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)] items-start gap-4 sm:gap-6">
      <section aria-label="Inbox items" className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Segmented
            label="Filter"
            segments={segments(counts)}
            value={filter}
            onChange={setFilter}
          />
          <SortControl sort={sort} onSort={setSort} />
        </div>
        <InboxList
          list={list}
          rows={rows}
          taskOf={taskOf}
          empty={FILTERS[filter].empty}
          cursor={cursor}
          selected={selected}
          onOpen={open}
        />
        <Truncated shown={list.data?.length} total={total} />
      </section>
      <div className="sticky top-4 min-w-0">
        {item.opened && (
          <ItemPane
            item={item.opened}
            run={item.run}
            project={projectName}
            note={item.note}
            onNote={item.setNote}
            onDecide={item.decide}
            answering={item.answering}
            error={item.error}
          />
        )}
      </div>
    </div>
  );
}

/** The header's command box answers the opened item's gate as its buttons and keys do. */
function useInboxPageActions(item: ReturnType<typeof useOpened>) {
  const decide = (answer: Decision) => () => {
    item.decide(answer);
  };
  usePageActions(
    item.decidable && !item.answering
      ? [
          {
            id: "inbox:approve",
            label: "Approve",
            detail: item.opened?.title,
            run: decide("approve"),
          },
          {
            id: "inbox:reject",
            label: "Reject",
            detail: item.opened?.title,
            run: decide("reject"),
          },
        ]
      : [],
  );
}

/** Open the first item while none is: the pane, always beside the list, is never empty while the list is not. */
function useOpenFirst(
  order: readonly Notification[],
  selected: number | undefined,
  onSelect: (id: number | undefined) => void,
) {
  const first = order[0]?.id;
  useEffect(() => {
    if (selected === undefined && first !== undefined) {
      onSelect(first);
    }
  }, [selected, first, onSelect]);
}

/** The list is one page, the newest: say so when the filter holds more than it shows. */
function Truncated({ shown, total }: { shown: number | undefined; total: number | undefined }) {
  if (shown === undefined || total === undefined || shown >= total) {
    return null;
  }
  return (
    <p className="text-sm text-muted-foreground">
      Showing the newest {shown} of {total}.
    </p>
  );
}

function InboxList({
  list,
  rows,
  taskOf,
  empty,
  cursor,
  selected,
  onOpen,
}: {
  list: UseQueryResult<Notification[]>;
  rows: readonly InboxRow[];
  taskOf: ReturnType<typeof useInboxTasks>;
  empty: string;
  cursor: number | undefined;
  selected: number | undefined;
  onOpen: (item: Notification) => void;
}) {
  if (list.isPending) {
    return <Loading label="Loading notifications…" />;
  }
  if (list.isError) {
    return (
      <ErrorState message="Could not load the notifications." onRetry={() => void list.refetch()} />
    );
  }
  if (rows.length === 0) {
    return <Empty title={empty} />;
  }
  return (
    <ul aria-label="Items" className="flex flex-col gap-0.5">
      {rows.map((row) => {
        const [newest] = row.items;
        if (!newest) return null;
        const ids = new Set(row.items.map((each) => each.id));
        return (
          <InboxRowView
            key={row.key}
            row={row}
            task={taskOf(row)}
            active={cursor !== undefined && ids.has(cursor)}
            opened={selected !== undefined && ids.has(selected)}
            onOpen={() => {
              onOpen(newest);
            }}
          />
        );
      })}
    </ul>
  );
}
