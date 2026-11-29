import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import {
  notificationCountQuery,
  notificationsQuery,
  projectsQuery,
  type NotificationQuery,
} from "@/api/queries";
import { ItemPane } from "@/components/inbox/item-pane";
import {
  groupInbox,
  shownOrder,
  type DaySection,
  type Notification,
} from "@/components/inbox/model";
import { RunGroupView } from "@/components/inbox/run-group";
import { useInboxKeys } from "@/components/inbox/use-inbox-keys";
import { useOpened } from "@/components/inbox/use-opened";
import { Empty, ErrorState, Loading } from "@/components/states";
import { cn } from "@/lib/utils";

// The inbox (docs/spec/11-ui-and-notifications.md, Inbox): one view filtered by scope, a project's or every one.

const FILTERS = [
  {
    id: "waiting",
    label: "Waiting on you",
    query: { resolved: "false" },
    empty: "Nothing is waiting on you",
  },
  {
    id: "blocked",
    label: "Blocked",
    query: { resolved: "false", kind: "task_held" },
    empty: "No task is held",
  },
  {
    id: "failed",
    label: "Failed",
    query: { resolved: "false", kind: "run_failed" },
    empty: "No run failed",
  },
  { id: "history", label: "History", query: { resolved: "all" }, empty: "No notifications yet" },
] as const satisfies readonly {
  id: string;
  label: string;
  query: NotificationQuery;
  empty: string;
}[];

type Filter = (typeof FILTERS)[number];

export interface InboxProps {
  /** The project whose notifications to show; every project's when omitted. */
  project?: string | undefined;
  /** The opened item's id. */
  selected: number | undefined;
  onSelect: (id: number | undefined) => void;
}

function FilterButton({
  filter,
  scope,
  active,
  onPick,
}: {
  filter: Filter;
  scope: NotificationQuery;
  active: boolean;
  onPick: () => void;
}) {
  const count = useQuery(notificationCountQuery({ ...scope, ...filter.query }));
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onPick}
      className={cn(
        "flex items-center gap-1.5 rounded-md border px-3 py-1 text-sm",
        active ? "border-sage bg-card font-medium text-ink" : "text-ink-muted hover:text-ink",
      )}
    >
      {filter.label} <span className="font-mono text-xs font-bold">{count.data ?? "–"}</span>
    </button>
  );
}

export function Inbox({ project, selected, onSelect }: InboxProps) {
  const [filter, setFilter] = useState<Filter>(FILTERS[0]);
  const scope: NotificationQuery = useMemo(() => (project ? { project } : {}), [project]);
  const list = useQuery(notificationsQuery({ ...scope, ...filter.query }));
  const total = useQuery(notificationCountQuery({ ...scope, ...filter.query })); // its button's count
  const projects = useQuery(projectsQuery);
  const sections = useMemo(() => groupInbox(list.data ?? [], new Date()), [list.data]);
  const order = useMemo(() => shownOrder(sections), [sections]);
  const [cursor, setCursor] = useState<number>();
  const item = useOpened(order, selected, onSelect);
  const open = (each: Notification) => {
    setCursor(each.id);
    item.open(each);
  };
  const close = () => {
    onSelect(undefined);
  };
  useInboxKeys({ order, cursor, setCursor, open, decide: item.decide, close });
  useOpenFirst(order, selected, onSelect);
  const projectName =
    project ?? projects.data?.find((known) => known.id === item.opened?.project_id)?.name;

  return (
    <div className="grid items-start gap-6 xl:grid-cols-[26rem_minmax(0,1fr)]">
      <section className="flex min-w-0 flex-col gap-4">
        <Filters scope={scope} filter={filter} onPick={setFilter} />
        <InboxList
          list={list}
          sections={sections}
          empty={filter.empty}
          cursor={cursor}
          selected={selected}
          onOpen={open}
        />
        <Truncated shown={list.data?.length} total={total.data} />
      </section>
      <OpenedPane opened={item} project={projectName} onClose={close} />
    </div>
  );
}

/** On a wide screen, where the pane has its column, open the first item while none is: the pane is never empty. */
function useOpenFirst(
  order: readonly Notification[],
  selected: number | undefined,
  onSelect: (id: number | undefined) => void,
) {
  const first = order[0]?.id;
  useEffect(() => {
    if (selected === undefined && first !== undefined && window.matchMedia(WIDE).matches) {
      onSelect(first);
    }
  }, [selected, first, onSelect]);
}

/** Two panes from 1280 px (Tailwind's `xl`). */
const WIDE = "(min-width: 1280px)";

/** The opened item's pane; nothing while none is open (the list is empty, or the screen narrow). */
function OpenedPane({
  opened,
  project,
  onClose,
}: {
  opened: ReturnType<typeof useOpened>;
  project: string | undefined;
  onClose: () => void;
}) {
  if (!opened.opened) {
    return null;
  }
  return (
    <ItemPane
      item={opened.opened}
      run={opened.run}
      project={project}
      note={opened.note}
      onNote={opened.setNote}
      onDecide={opened.decide}
      answering={opened.answering}
      error={opened.error}
      onClose={onClose}
    />
  );
}

function Filters({
  scope,
  filter,
  onPick,
}: {
  scope: NotificationQuery;
  filter: Filter;
  onPick: (filter: Filter) => void;
}) {
  return (
    <div role="group" aria-label="Filter" className="flex flex-wrap gap-2">
      {FILTERS.map((each) => (
        <FilterButton
          key={each.id}
          filter={each}
          scope={scope}
          active={each.id === filter.id}
          onPick={() => {
            onPick(each);
          }}
        />
      ))}
    </div>
  );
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
  sections,
  empty,
  cursor,
  selected,
  onOpen,
}: {
  list: UseQueryResult<Notification[]>;
  sections: DaySection[];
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
  if (sections.length === 0) {
    return <Empty title={empty} />;
  }
  return (
    <div className="flex flex-col gap-4">
      {sections.map((section) => (
        <section key={section.day} aria-label={section.day} className="flex flex-col gap-2">
          <h2 className="text-base font-semibold">{section.day}</h2>
          <ul className="flex flex-col gap-3">
            {section.groups.map((group) => (
              <RunGroupView
                key={group.key}
                group={group}
                cursor={cursor}
                selected={selected}
                onOpen={onOpen}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
