import { useQuery } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { needsYouRows, useOpenNotifications } from "@/components/home/home-data";
import { ProjectChip } from "@/components/home/home-row";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import {
  NotificationTypeIcon,
  NotificationTypeLine,
} from "@/components/inbox/notification-type-icon";
import { askOf, type InboxRow, type Notification } from "@/components/inbox/model";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { Surface } from "@/components/ui/surface";
import { shortKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// Home's Inbox (docs/spec/11-ui-and-notifications.md, Home): what waits on a person, one row per task with its
// notification type's icon, as the inbox shows it, the first few (`HOME_SHOWN`). A row opens that item in the inbox,
// where its card holds the action; the row has no button of its own. The heading opens the inbox. What needs nobody (a
// failed or finished run's notice) is not here (`home-data.ts`).

/** Where a row opens: its item in the project's inbox on a project's home, else in yours, on Home (`/`). */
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
      to="/projects/$project/inbox"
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

const URGENT = new Set(["urgent", "high"]);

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
        project={across ? undefined : project}
        className="flex min-w-0 items-start gap-2.5 rounded-md px-2.5 py-2 hover:bg-paper-sunken/50"
      >
        <NotificationTypeIcon notificationType={item.notification_type} />
        <span className="flex min-w-0 flex-1 flex-col">
          <span
            className={cn("truncate text-sm text-ink", unread ? "font-semibold" : "font-medium")}
          >
            {title}
          </span>
          <NotificationTypeLine notificationType={item.notification_type} ask={askOf(item)} />
          <span className="mt-0.5 flex items-center gap-1.5 text-xs">
            {across && project && <ProjectChip name={project} />}
            {row.taskKey && (
              <span className="font-mono text-sage-ink">{shortKey(row.taskKey)}</span>
            )}
          </span>
        </span>
        <span className="flex shrink-0 flex-col items-end gap-1 text-xs text-muted-foreground">
          {priority && (
            <span
              className={cn(
                "font-mono",
                URGENT.has(priority) && "font-semibold text-status-failed",
              )}
            >
              {priority}
            </span>
          )}
          <RelativeTime value={item.created_at} />
        </span>
      </ItemLink>
    </li>
  );
}

/** Where the heading leads: the project's inbox, or yours across projects. */
function inboxLink(project: string | undefined): LinkProps {
  return project ? { to: "/projects/$project/inbox", params: { project } } : { to: "/" };
}

/** Needs you, of `project` or, without it, of every project (each row then names its project). */
export function NeedsYou({ project }: { project?: string | undefined }) {
  const list = useOpenNotifications(project);
  // one project's needs no list of every project (which a public view's visitor may not read)
  const projects = useQuery({ ...projectsQuery, enabled: project === undefined });
  const names = new Map(projects.data?.map((known) => [known.id, known.name]));
  const rows = needsYouRows(list.data ?? []);
  const taskOf = useInboxTasks(rows, project);
  const link = inboxLink(project);
  return (
    <HomeSection id="home-needs-you" title="Inbox" count={list.data && rows.length} link={link}>
      {list.isPending && <Loading label="Loading the inbox…" />}
      {list.isError && (
        <ErrorState message="Could not load the inbox." onRetry={() => void list.refetch()} />
      )}
      {list.data && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing in the inbox.</p>
      )}
      {rows.length > 0 && (
        <Surface padding="none" className="flex grow flex-col p-1">
          <ul aria-label="Inbox" className="flex flex-col">
            {rows.slice(0, HOME_SHOWN).map((row) => {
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
          <More hidden={rows.length - HOME_SHOWN} link={link} />
        </Surface>
      )}
    </HomeSection>
  );
}
