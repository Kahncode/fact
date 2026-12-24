import { shortKey, taskRepo } from "@/lib/task-key";

// The tasks a task waits on, as its Status cell's detail line shows them (`@/lib/task-status` writes the line).

/** A task it waits on, as short as it reads: `#12` in the same repository, `docs-site#12` in another. */
export function waitKeyLabel(key: string, own: string): string {
  const repo = taskRepo(key);
  if (!repo || repo.toLowerCase() === taskRepo(own)?.toLowerCase()) return shortKey(key);
  return `${repo.split("/").pop() ?? repo}${shortKey(key)}`;
}
