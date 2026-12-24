import { Link } from "@tanstack/react-router";

import type { Task } from "@/api/task-queries";

/** The task's title, whole: the link the item follows. */
export function TaskItemTitle({ project, task }: { project: string; task: Task }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/tasks/$key"
      params={{ project, key: task.key }}
      className="hover:underline focus-visible:outline-none"
    >
      {task.title || task.key}
    </Link>
  );
}
