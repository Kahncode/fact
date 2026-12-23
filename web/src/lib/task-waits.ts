import type { Schemas } from "@/api/client";
import { shortKey, taskRepo } from "@/lib/task-key";

// The tasks a task waits on, as its Status cell's detail line shows them (`@/lib/task-status` writes the line): each
// one's short label, and the open tasks that wait on a planned one.

type Task = Schemas["TaskOut"];

/** A task it waits on, as short as it reads: `#12` in the same repository, `docs-site#12` in another. */
export function waitKeyLabel(key: string, own: string): string {
  const repo = taskRepo(key);
  if (!repo || repo.toLowerCase() === taskRepo(own)?.toLowerCase()) return shortKey(key);
  return `${repo.split("/").pop() ?? repo}${shortKey(key)}`;
}

/** The open tasks of the list that wait on `task` through a blocked-by link or a `Depends on` line. */
export function blockedByTask(task: Task, all: Iterable<Task>): string[] {
  const own = task.key.toLowerCase();
  const waits = (other: Task) =>
    [...other.blocked_by, ...other.depends_on].some((key) => key.toLowerCase() === own);
  return [...all].filter(waits).map((other) => other.key);
}
