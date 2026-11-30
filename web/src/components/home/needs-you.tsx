import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { needsYouRows, useOpenNotifications } from "@/components/home/home-data";
import { askOf, KIND_DOT, type InboxRow, type Notification } from "@/components/inbox/model";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { shortKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// Home's Needs you (docs/spec/11-ui-and-notifications.md, Home): what waits on a person, one row per task, as the
// inbox groups it. A row opens that item in the inbox, where its card holds the action; the row has no button of its
// own. What needs nobody (a usage-limit wait, a finished run's notice) is not here (`home-data.ts`).

/** Where a row opens: its item in its project's inbox, or in the inbox Home shows for an item of no project. */
function ItemLink({
  item,
  project,
  className,
  children,
}: {
  item: Notification;
  project: string | undefined;
  className: string;
  children: ReactNode;
}) {
  return project ? (
    <Link
      to="/$project/inbox"
      params={{ project }}
      search={{ item: item.id }}
      className={className}
    >
      {children}
    </Link>
  ) : (
    <Link to="/" search={{ item: item.id }} className={className}>
      {children}
    </Link>
  );
}

function Row({
  row,
  title,
  priority,
  project,
  across,
}: {
  row: InboxRow;
  title: string;
  priority: string | undefined;
  project: string | undefined;
  across: boolean;
}) {
  const [item] = row.items;
  if (!item) return null;
  const unread = row.items.some((each) => each.read_at === null);
  return (
    <li>
      <ItemLink
        item={item}
        project={project}
        className="flex min-w-0 items-start gap-3 px-3 py-2 hover:bg-paper-sunken/50"
      >
        <span
          aria-hidden="true"
          className={cn(
            "mt-1.5 size-2 shrink-0 rounded-full",
            KIND_DOT[item.kind] ?? "bg-status-queued",
          )}
        />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className={cn("truncate text-sm text-ink", unread && "font-semibold")}>
            {title}
          </span>
          <span className="truncate text-xs text-muted-foreground">{askOf(item)}</span>
        </span>
        <span className="flex shrink-0 flex-col items-end gap-0.5 text-xs text-muted-foreground">
          <span className="flex gap-2">
            {across && project && <span>{project}</span>}
            {row.taskKey && <span className="font-mono">{shortKey(row.taskKey)}</span>}
            {priority && <span className="font-mono">{priority}</span>}
          </span>
          <RelativeTime value={item.created_at} />
        </span>
      </ItemLink>
    </li>
  );
}

/** Needs you, of `project` or, without it, of every project (each row then names its project). */
export function NeedsYou({ project }: { project?: string | undefined }) {
  const list = useOpenNotifications(project);
  const projects = useQuery(projectsQuery);
  const names = new Map(projects.data?.map((known) => [known.id, known.name]));
  const rows = needsYouRows(list.data ?? []);
  const taskOf = useInboxTasks(rows);
  return (
    <section aria-labelledby="home-needs-you" className="flex flex-col gap-3">
      <h2 id="home-needs-you" className="text-lg font-semibold">
        Needs you{" "}
        <span className="font-mono text-base font-bold">{list.data ? rows.length : "–"}</span>
      </h2>
      {list.isPending && <Loading label="Loading what needs you…" />}
      {list.isError && (
        <ErrorState message="Could not load what needs you." onRetry={() => void list.refetch()} />
      )}
      {list.data && rows.length === 0 && (
        <p className="text-muted-foreground">Nothing needs you.</p>
      )}
      {rows.length > 0 && (
        <ul aria-label="Needs you" className="flex flex-col rounded-md border bg-card py-1">
          {rows.map((row) => {
            const item = row.items[0];
            const task = taskOf(row);
            const owner =
              project ?? (item?.project_id == null ? undefined : names.get(item.project_id));
            return (
              <Row
                key={row.key}
                row={row}
                title={[task?.title, row.taskKey].find(Boolean) ?? item?.title ?? ""}
                priority={task ? (task.effective_priority ?? task.priority) : undefined}
                project={owner}
                across={!project}
              />
            );
          })}
        </ul>
      )}
    </section>
  );
}
