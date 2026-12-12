import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import {
  notificationCountQuery,
  notificationsQuery,
  projectsQuery,
  type NotificationQuery,
} from "@/api/queries";
import {
  InboxSideNav,
  NotificationTypeChips,
  ResolvedSwitch,
  SortControl,
  type NotificationTypeChoice,
} from "@/components/inbox/inbox-filters";
import { IdleProjectRows } from "@/components/inbox/idle-projects";
import { InboxRowView } from "@/components/inbox/inbox-row";
import { ItemPane } from "@/components/inbox/item-pane";
import {
  groupRows,
  NOTIFICATION_TYPE_FILTERS,
  sortRows,
  type InboxRow,
  type InboxSort,
  type NotificationTypeFilter,
  type Notification,
} from "@/components/inbox/model";
import { useIdleProjects } from "@/components/inbox/use-idle-projects";
import { useInboxKeys } from "@/components/inbox/use-inbox-keys";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { useOpened } from "@/components/inbox/use-opened";
import { SidebarSlot } from "@/components/page";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { Heading } from "@/components/ui/heading";
import { allowed, ProjectAccess, useAllowed } from "@/lib/access";
import { cn } from "@/lib/utils";

// The inbox (docs/spec/11-ui-and-notifications.md, Inbox), direction A: a quiet list beside the opened item, filtered
// by scope, a project's or every one. One list of everything open, each row its notification type's icon (a question, a
// review, a failure, a held task; muted when it only informs), one row per task, sorted by the task's priority or by
// time. The notification type chips narrow it; Resolved adds the resolved items, dimmed, below the open ones, so
// nothing open moves. In a project's Inbox tab these controls sit in the tab's left sidebar (`SideNav`), so the list
// column holds only the list; on Home (no project tabs) they stay above the list. A project's Inbox is every reader's
// (a viewer, a public view's visitor): its answers are disabled and nothing is marked read for them. Across projects,
// each item is shown with its own project's access.

export interface InboxProps {
  /** The project whose notifications to show; every project's when omitted. */
  project?: string | undefined;
  /** Show each row's project as a chip: the inbox across projects. */
  showProject?: boolean;
  /** The opened item's id. */
  selected: number | undefined;
  onSelect: (id: number | undefined) => void;
  /** Where the filters, the sort and the Resolved switch go: above the list (Home), or in a left sidebar (a project's tab). */
  controls?: "above" | "sidebar" | undefined;
  /**
   * The page's title, with a sidebar: laid out here so the sidebar starts level with it (beside the title, as every
   * tab's sidebar does) and the title sits over the list and the pane.
   */
  title?: ReactNode;
}

/** Whether the row is addressed to the factory, not a project: shown only in Home's inbox, under Factory. */
function isFactory(row: InboxRow): boolean {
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
function useRows(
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

const NO_COUNTS: Record<NotificationTypeFilter, undefined> = {
  action: undefined,
  instruction: undefined,
  prs_ready: undefined,
  run_failed: undefined,
  draft_saved: undefined,
  task_filed: undefined,
};

function emptyText(notificationType: NotificationTypeChoice): string {
  if (notificationType === "all") return "Nothing in your inbox";
  const filter: { label: string; empty?: string } = NOTIFICATION_TYPE_FILTERS[notificationType];
  return filter.empty ?? `No ${filter.label.toLowerCase()}`;
}

export function Inbox({
  project,
  showProject = false,
  selected,
  onSelect,
  controls = "above",
  title,
}: InboxProps) {
  const [notificationType, setNotificationType] = useState<NotificationTypeChoice>("all");
  const [resolved, setResolved] = useState(false);
  const [sort, setSort] = useState<InboxSort>("priority");
  const scope: NotificationQuery = useMemo(() => (project ? { project } : {}), [project]);
  const { list, listed, rows, taskOf, counts, total, order } = useRows(
    scope,
    notificationType,
    resolved,
    sort,
  );
  const stored = useQuery(notificationCountQuery({ ...scope, resolved: "false" })).data;
  const [cursor, setCursor] = useState<number>();
  // one project's needs no list of every project (which a public view's visitor may not read)
  const projects = useQuery({ ...projectsQuery, enabled: project === undefined });
  const here = useAllowed();
  const accessOf = (each: Notification) =>
    projects.data?.find((known) => known.id === each.project_id)?.access;
  // across projects, an item about no project is the factory's, which only a factory admin sees
  const writes = (each: Notification) =>
    project !== undefined
      ? here.write
      : each.project_id == null ||
        allowed({ access: accessOf(each) ?? "read", signedIn: true }).write;
  const visible = useMemo(
    () => new Set(rows.flatMap((row) => row.items.map((each) => each.id))),
    [rows],
  );
  const next = (id: number) => {
    const at = rows.findIndex((row) => row.items.some((each) => each.id === id));
    return (rows[at + 1] ?? rows[at - 1])?.items[0]?.id;
  };
  const item = useOpened(listed, selected, onSelect, {
    project,
    writes,
    shown: (id) => visible.has(id),
    next,
  });
  const open = (each: Notification) => {
    setCursor(each.id);
    item.open(each);
  };
  useInboxKeys({ order, cursor, setCursor, open, decide: item.decide });
  useOpenFirst(order, list.data !== undefined, selected, item.hidden, onSelect);
  const nameOf = (id: number | null | undefined) =>
    projects.data?.find((known) => known.id === id)?.name;
  const projectName = project ?? nameOf(item.opened?.project_id);

  const idle = useIdleProjects(project);
  // Nothing open at all: no controls, no list and no pane, only the sketch, across the whole width.
  if (list.data?.length === 0 && !item.opened && idle.length === 0) {
    return (
      <>
        {controls === "sidebar" && title}
        <div className="w-full">
          <Empty title="Nothing in your inbox" sketch="coffee" size="page">
            You&apos;re free!
          </Empty>
        </div>
      </>
    );
  }

  const sidebar = controls === "sidebar";
  return (
    // The list and the opened item side by side at every width, in columns whose widths never follow what they hold:
    // switching filters, loading or an empty list moves nothing. In a project's tab the controls' sidebar comes first:
    // beside them from `lg`, across the top below it (as a tab's sidebar sits above its page), so a phone never
    // scrolls sideways.
    <div
      className={cn(
        "relative grid w-full grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)] items-start gap-4 sm:gap-6",
        sidebar &&
          "lg:grid-cols-[13rem_clamp(min(16rem,40%),30%,23.75rem)_minmax(0,1fr)] min-[108rem]:grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)]",
      )}
    >
      {sidebar && (
        <SidebarSlot className="col-span-2 lg:col-span-1 lg:col-start-1 lg:row-span-2 lg:row-start-1 lg:w-auto min-[108rem]:w-52">
          <InboxSideNav
            value={notificationType}
            counts={counts ?? NO_COUNTS}
            total={total}
            onChange={setNotificationType}
            sort={sort}
            onSort={setSort}
            resolved={resolved}
            onResolved={setResolved}
            className="lg:top-4 lg:w-auto"
          />
        </SidebarSlot>
      )}
      {sidebar && title !== undefined && (
        <div className="col-span-2 lg:col-start-2 min-[108rem]:col-start-1">{title}</div>
      )}
      <section aria-label="Inbox items" className="flex min-w-0 flex-col gap-3">
        {!sidebar && (
          <div className="flex flex-col gap-2">
            <NotificationTypeChips
              value={notificationType}
              counts={counts ?? NO_COUNTS}
              total={total}
              onChange={setNotificationType}
            />
            <div className="flex items-center justify-between gap-2">
              <ResolvedSwitch on={resolved} onChange={setResolved} />
              <SortControl sort={sort} onSort={setSort} />
            </div>
          </div>
        )}
        <IdleProjectRows projects={idle} showProject={showProject} />
        <InboxList
          list={list}
          rows={rows}
          taskOf={taskOf}
          empty={emptyText(notificationType)}
          hideEmpty={idle.length > 0 && notificationType === "all"}
          onClear={
            notificationType === "all"
              ? undefined
              : () => {
                  setNotificationType("all");
                }
          }
          projectOf={showProject ? nameOf : undefined}
          cursor={cursor}
          selected={selected}
          onOpen={open}
        />
        <Truncated shown={list.data?.length} total={stored} />
      </section>
      <div className="sticky top-4 min-w-0">
        {item.opened && (
          <OpenedAccess
            across={project === undefined}
            access={item.opened.project_id == null ? "admin" : accessOf(item.opened)}
          >
            <ItemPane
              item={item.opened}
              run={item.run}
              project={projectName}
              note={item.note}
              onNote={item.setNote}
              onDecide={item.decide}
              answering={item.answering}
              error={item.error}
              stopping={item.stopping}
              onStopping={item.setStopping}
            />
          </OpenedAccess>
        )}
      </div>
    </div>
  );
}

/** The opened item as its project's role sees it, across projects; in a project's Inbox, the project's own access. */
function OpenedAccess({
  across,
  access,
  children,
}: {
  across: boolean;
  access: Schemas["ProjectOut"]["access"] | undefined;
  children: ReactNode;
}) {
  return across ? <ProjectAccess access={access}>{children}</ProjectAccess> : <>{children}</>;
}

/**
 * Open the first item while none shows (nothing selected, or the selection resolved or filtered out), or none when the
 * list is empty: the pane, always beside the list, is never empty while the list is not, nor shows what it does not.
 */
function useOpenFirst(
  order: readonly Notification[],
  loaded: boolean,
  selected: number | undefined,
  hidden: boolean,
  onSelect: (id: number | undefined) => void,
) {
  const first = order[0]?.id;
  useEffect(() => {
    if (loaded && (hidden || selected === undefined) && first !== selected) {
      onSelect(first);
    }
  }, [loaded, hidden, selected, first, onSelect]);
}

/** The open list is one page, the newest: say so when there are more than it shows. */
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
  hideEmpty,
  onClear,
  projectOf,
  cursor,
  selected,
  onOpen,
}: {
  list: UseQueryResult<Notification[]>;
  rows: readonly InboxRow[];
  taskOf: ReturnType<typeof useInboxTasks>;
  empty: string;
  /** Another row already fills the list (an idle project): no sketch under it. */
  hideEmpty: boolean;
  /** Back to every notification type, when a type emptied the list. */
  onClear: (() => void) | undefined;
  projectOf: ((id: number | null | undefined) => string | undefined) | undefined;
  cursor: number | undefined;
  selected: number | undefined;
  onOpen: (item: Notification) => void;
}) {
  if (list.isPending) {
    return <Loading label="Loading the inbox…" />;
  }
  if (list.isError) {
    return <ErrorState message="Could not load the inbox." onRetry={() => void list.refetch()} />;
  }
  if (rows.length === 0) {
    // with everything open listed, only a filter (a notification type, then Resolved) can empty it: a quiet line
    return hideEmpty ? null : <NoMatch title={empty} onClear={onClear} />;
  }
  const itemList = (label: string, shown: readonly InboxRow[]) => (
    <ul aria-label={label} className="flex flex-col gap-0.5">
      {shown.map((row) => {
        const [newest] = row.items;
        if (!newest) return null;
        const ids = new Set(row.items.map((each) => each.id));
        return (
          <InboxRowView
            key={row.key}
            row={row}
            task={taskOf(row)}
            project={projectOf?.(newest.project_id)}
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
  const factory = rows.filter(isFactory);
  if (factory.length === 0) return itemList("Items", rows);
  const others = rows.filter((row) => !isFactory(row));
  return (
    <div className="flex flex-col gap-3">
      <section aria-labelledby="inbox-factory" className="flex flex-col gap-1">
        <Heading id="inbox-factory" level="label" className="px-3">
          Factory
        </Heading>
        {itemList("Factory items", factory)}
      </section>
      {others.length > 0 && itemList("Items", others)}
    </div>
  );
}
