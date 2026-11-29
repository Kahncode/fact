import { useQuery } from "@tanstack/react-query";

import { projectsQuery, runQuery } from "@/api/queries";
import { RowChips } from "@/components/inbox/chips";
import { TaskLink } from "@/components/links";
import { SEVERITY_DOT, type Notification, type RunGroup } from "@/components/inbox/model";
import { RelativeTime } from "@/components/relative-time";
import { cn } from "@/lib/utils";

interface GroupProps {
  group: RunGroup;
  cursor: number | undefined;
  selected: number | undefined;
  onOpen: (item: Notification) => void;
}

function Row({
  item,
  run,
  active,
  opened,
  onOpen,
}: {
  item: Notification;
  run: Parameters<typeof RowChips>[0]["run"];
  active: boolean;
  opened: boolean;
  onOpen: (item: Notification) => void;
}) {
  return (
    <li
      onClick={(event) => {
        // the row opens the item; its links (PRs, task) open their own pages
        if (!(event.target as HTMLElement).closest("a, button")) onOpen(item);
      }}
      className={cn(
        "flex cursor-pointer flex-col gap-1 rounded-md px-2 py-1.5 transition-colors hover:bg-paper-sunken/60 @sm:flex-row @sm:items-center @sm:gap-3",
        active && "bg-accent",
        opened && "bg-paper-sunken ring-1 ring-sage",
      )}
    >
      <button
        type="button"
        aria-current={opened ? "true" : undefined}
        onClick={() => {
          onOpen(item);
        }}
        className="flex min-w-0 flex-1 items-center gap-2 text-left text-sm focus-visible:outline-none"
      >
        <span
          aria-hidden="true"
          className={cn(
            "size-2 shrink-0 rounded-full",
            SEVERITY_DOT[item.severity] ?? "bg-status-queued",
          )}
        />
        <span className={cn("truncate", item.read_at === null && "font-semibold")}>
          {item.title}
        </span>
      </button>
      <span className="flex min-w-0 shrink-0 flex-wrap items-center gap-x-2 gap-y-1 pl-4 @sm:pl-0">
        <RowChips item={item} run={run} />
        <span className="text-xs whitespace-nowrap text-muted-foreground">
          <RelativeTime value={item.created_at} />
        </span>
      </span>
    </li>
  );
}

/** One run's notifications under its task (`TaskLink`); the run is read once for its task and PRs. */
export function RunGroupView({ group, cursor, selected, onOpen }: GroupProps) {
  const run = useQuery({ ...runQuery(group.runId ?? ""), enabled: group.runId !== null });
  const projects = useQuery(projectsQuery);
  const project = projects.data?.find((known) => known.id === run.data?.project_id)?.name;
  const heading = run.data?.task_key ?? (group.runId ? "Run" : "Factory");
  return (
    <li className="flex flex-col gap-0.5">
      <h3 className="px-2 text-xs text-muted-foreground">
        {run.data ? (
          <TaskLink project={project} taskKey={run.data.task_key} url={run.data.task_url} />
        ) : (
          <span className="font-mono">{heading}</span>
        )}
      </h3>
      <ul aria-label={heading} className="flex flex-col">
        {group.items.map((item) => (
          <Row
            key={item.id}
            item={item}
            run={run.data}
            active={item.id === cursor}
            opened={item.id === selected}
            onOpen={onOpen}
          />
        ))}
      </ul>
    </li>
  );
}
