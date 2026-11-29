import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { notificationCountQuery, notificationsQuery } from "@/api/queries";
import { SEVERITY_DOT, type Notification } from "@/components/inbox/model";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { cn } from "@/lib/utils";

// Home's inbox widget (docs/spec/11-ui-and-notifications.md, Home): what is waiting on you, newest first. An item
// opens in the project's Inbox tab, or, across projects, in the inbox Home shows for `?item=<id>`.

const SHOWN = 5;

function ItemLink({ item, project }: { item: Notification; project: string | undefined }) {
  const className = cn("min-w-0 flex-1 truncate hover:underline", !item.read_at && "font-semibold");
  return project ? (
    <Link
      to="/$project/inbox"
      params={{ project }}
      search={{ item: item.id }}
      className={className}
    >
      {item.title}
    </Link>
  ) : (
    <Link to="/" search={{ item: item.id }} className={className}>
      {item.title}
    </Link>
  );
}

export function InboxWidget({ project }: { project?: string | undefined }) {
  const scope = { resolved: "false", ...(project && { project }) } as const;
  const list = useQuery(notificationsQuery({ ...scope, limit: SHOWN }));
  const count = useQuery(notificationCountQuery(scope));
  return (
    <section aria-labelledby="home-inbox" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="home-inbox" className="text-lg font-semibold">
          Waiting on you <span className="font-mono text-base font-bold">{count.data ?? "–"}</span>
        </h2>
        {project && (
          <Link
            to="/$project/inbox"
            params={{ project }}
            className="text-sm text-sage-ink hover:underline"
          >
            Inbox
          </Link>
        )}
      </div>
      {list.isPending && <Loading label="Loading the inbox…" />}
      {list.isError && (
        <ErrorState message="Could not load the inbox." onRetry={() => void list.refetch()} />
      )}
      {list.data?.length === 0 && (
        <p className="text-muted-foreground">Nothing is waiting on you.</p>
      )}
      {list.data && list.data.length > 0 && (
        <ul aria-label="Waiting on you" className="flex flex-col rounded-md border bg-card py-1">
          {list.data.map((item) => (
            <li key={item.id} className="flex items-center gap-2 px-3 py-1.5 text-sm">
              <span
                aria-hidden="true"
                className={cn(
                  "size-2 shrink-0 rounded-full",
                  SEVERITY_DOT[item.severity] ?? "bg-status-queued",
                )}
              />
              <ItemLink item={item} project={project} />
              <span className="shrink-0 text-xs text-muted-foreground">
                <RelativeTime value={item.created_at} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
