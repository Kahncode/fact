import { shortKey, taskRepo } from "@/lib/task-key";

// The tasks a task waits on, as its Status cell's detail line shows them (`@/lib/task-status` writes the line).

/** A task it waits on, as short as it reads: `#12` in the same repository, `docs-site#12` in another. */
export function waitKeyLabel(key: string, own: string): string {
  const repo = taskRepo(key);
  if (!repo || repo.toLowerCase() === taskRepo(own)?.toLowerCase()) return shortKey(key);
  return `${repo.split("/").pop() ?? repo}${shortKey(key)}`;
}

/** How many keys a line (a table's row, a card's tags) and a task page's sidebar list before the rest is folded. */
export const KEYS_ON_LINE = 3;
export const KEYS_IN_SECTION = 5;

/** The first `limit` keys, and the rest to fold; one key alone is never folded, since "+1 more" is as wide as it. */
export function foldKeys(
  keys: readonly string[],
  limit: number,
): { shown: readonly string[]; rest: readonly string[] } {
  if (keys.length <= limit + 1) return { shown: keys, rest: [] };
  return { shown: keys.slice(0, limit), rest: keys.slice(limit) };
}
