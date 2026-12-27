import type { Task } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { otherLabels } from "@/lib/task-labels";
import { taskStatus } from "@/lib/task-status";
import { Tag } from "@/components/ui/chip";
import { StatusDot } from "@/components/ui/status-dot";

// Pieces the Tasks page and a task's page share: the state badge, a row's task, its labels.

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
