import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { InboxRowView } from "@/components/inbox/inbox-row";
import type { InboxRow, Notification } from "@/components/inbox/model";
import { NARROW_LIST } from "@/components/inbox/narrow-row";
import type { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { isFactory } from "@/components/inbox/use-rows";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { Heading } from "@/components/ui/heading";
import { cn } from "@/lib/utils";

/** The open list is one page, the newest: say so when there are more than it shows. */
export function Truncated({
  shown,
  total,
}: {
  shown: number | undefined;
  total: number | undefined;
}) {
  if (shown === undefined || total === undefined || shown >= total) {
    return null;
  }
  return (
    <p className="text-sm text-muted-foreground">
      Showing the newest {shown} of {total}.
    </p>
  );
}

export function InboxList({
  list,
  rows,
  taskOf,
  empty,
  hideEmpty,
  starved,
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
  /** Projects with a problem to fix fill the list above, or are not read: no quiet line under them. */
  hideEmpty: boolean;
  /** The starved projects' rows, undefined when none shows: after the open rows, above the resolved ones. */
  starved: ReactNode | undefined;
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
    return (
      <ErrorState
        message="Could not load the inbox"
        error={list.error}
        onRetry={() => void list.refetch()}
      />
    );
  }
  if (rows.length === 0) {
    // with everything open listed, only a filter (a notification type, then Resolved) can empty it: a quiet line
    return starved ?? (hideEmpty ? null : <NoMatch title={empty} onClear={onClear} />);
  }
  const itemList = (label: string, shown: readonly InboxRow[]) => (
    <ul aria-label={label} className={cn("flex flex-col gap-0.5", NARROW_LIST)}>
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
  const others = rows.filter((row) => !isFactory(row));
  // the starved rows go between the open and the resolved ones, so only they split the list
  const isOpen = (row: InboxRow) => !starved || row.items[0]?.resolved_at === null;
  const open = others.filter(isOpen);
  const resolved = others.filter((row) => !isOpen(row));
  // one shape whatever it holds: starved projects or factory items read late never mount the rows again
  return (
    <div className="flex flex-col gap-3">
      {factory.length > 0 && (
        <section aria-labelledby="inbox-factory" className="flex flex-col gap-1">
          <Heading id="inbox-factory" level="label" className="lg:px-3">
            Factory
          </Heading>
          {itemList("Factory items", factory)}
        </section>
      )}
      {open.length > 0 && itemList("Items", open)}
      {starved}
      {resolved.length > 0 && itemList("Resolved items", resolved)}
    </div>
  );
}
