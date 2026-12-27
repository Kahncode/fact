import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import type { Task } from "@/api/task-queries";
import { RelativeTime } from "@/components/relative-time";
import { TaskLink } from "@/components/links";
import { StatusBadge } from "@/components/runs/run-bits";
import { otherLabels } from "@/lib/task-labels";
import { taskStatus } from "@/lib/task-status";
import { Tag } from "@/components/ui/chip";
import { StatusDot } from "@/components/ui/status-dot";

// Pieces the Tasks page and a task's page share: the state badge, a run of the task.

/** The task's one state (`@/lib/task-status`), as its dot and word. */
export function TaskStateBadge({ task }: { task: Task }) {
  const status = taskStatus(task);
  return (
    <span className="inline-flex items-center gap-1.5 text-sm whitespace-nowrap">
      <StatusDot status={status.tone} />
      {status.label}
    </span>
  );
}

/** A run of the task: its status (or how it ended), when, linking to its page. */
export function TaskRunLink({
  project,
  run,
}: {
  project: string;
  run: Pick<Schemas["TaskRun"], "id" | "status" | "outcome" | "created_at">;
}) {
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="inline-flex flex-wrap items-center gap-2 text-sm hover:underline"
    >
      <StatusBadge run={run} />
      <span className="text-muted-foreground">
        <RelativeTime value={run.created_at} />
      </span>
    </Link>
  );
}

/** A row's task: its key (the row's link, with its tracker icon) over its title. */
export function TaskCell({ project, task }: { project: string; task: Task }) {
  return (
    <div className="flex max-w-[28rem] min-w-0 flex-col">
      <TaskLink project={project} taskKey={task.key} url={task.url} row />
      <span className="truncate">{task.title}</span>
    </div>
  );
}

/** The task's other labels, as plain muted pills; none when the columns say them all. */
export function OtherLabels({ labels }: { labels: readonly string[] }) {
  const shown = otherLabels(labels);
  if (shown.length === 0) return null;
  return (
    <ul aria-label="Labels" className="flex flex-wrap gap-1">
      {shown.map((label) => (
        <li key={label}>
          <Tag muted>{label}</Tag>
        </li>
      ))}
    </ul>
  );
}
