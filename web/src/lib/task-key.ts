/** A task key's id alone: `gh:owner/repo#12` reads `#12`, `task:M1-02` reads `M1-02`. */
export function shortKey(taskKey: string): string {
  const hash = taskKey.lastIndexOf("#");
  if (hash !== -1) return taskKey.slice(hash);
  return taskKey.slice(taskKey.indexOf(":") + 1);
}
