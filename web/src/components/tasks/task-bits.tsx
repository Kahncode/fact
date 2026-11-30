import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import type { Task } from "@/api/task-queries";
import { RelativeTime } from "@/components/relative-time";
import { TaskLink } from "@/components/links";
import { StatusBadge } from "@/components/runs/run-bits";
import { STATE_LABELS } from "@/lib/tasks-search";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui/tooltip";

// Pieces the Tasks page and a task's page share: the state badge, a run of the task, the priority.

type TaskState = Schemas["TaskState"];

const STATE_TONES: Record<TaskState, string> = {
  ready: "bg-status-passed",
  running: "bg-status-running",
  blocked: "bg-status-queued",
  planned: "bg-status-queued",
  needs_human: "bg-status-waiting",
  closed: "bg-status-queued",
};

export function TaskStateBadge({ state }: { state: TaskState }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm whitespace-nowrap">
      <span
        aria-hidden="true"
        className={cn("size-2.5 shrink-0 rounded-full", STATE_TONES[state])}
      />
      {STATE_LABELS[state]}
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
      to="/$project/runs/$runId"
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

/** Its priority, and its effective priority beside it when a task waiting on it makes it higher. */
export function Priority({ task }: { task: Pick<Task, "priority" | "effective_priority"> }) {
  const effective = task.effective_priority;
  const higher = effective && effective !== task.priority;
  return (
    <span className="whitespace-nowrap">
      {task.priority}
      {higher && (
        <Tooltip content="A task waiting on this one has a higher priority">
          <span tabIndex={0} className="ml-1 text-xs text-muted-foreground">
            → {effective}
          </span>
        </Tooltip>
      )}
    </span>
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

/** What an optimistically queued task waits on, each a task link. */
export function After({ project, keys }: { project: string; keys: readonly string[] }) {
  if (keys.length === 0) return null;
  return (
    <span className="flex flex-wrap items-center gap-x-1 text-xs">
      after
      {keys.map((key) => (
        <TaskLink key={key} project={project} taskKey={key} short />
      ))}
    </span>
  );
}

/** Labels that repeat what the columns say (fact's own, and the type, priority and complexity labels). */
const FIELD_LABEL = /^(fact|type|priority|complexity):/i;

/** The task's other labels, as plain muted pills; none when it has only fact's. */
export function OtherLabels({ labels }: { labels: readonly string[] }) {
  const shown = labels.filter((label) => !FIELD_LABEL.test(label));
  if (shown.length === 0) return null;
  return (
    <ul aria-label="Labels" className="flex flex-wrap gap-1">
      {shown.map((label) => (
        <li
          key={label}
          className="rounded-full border px-2 text-xs leading-5 text-muted-foreground"
        >
          {label}
        </li>
      ))}
    </ul>
  );
}
