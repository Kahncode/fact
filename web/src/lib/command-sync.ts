import type { CommandContext, CommandItem } from "@/lib/commands";
import { shortKey, taskRepo } from "@/lib/task-key";

// The search box's Sync from GitHub (docs/spec/11-ui-and-notifications.md, Keyboard and search): when the text names
// an issue, one action syncs it from its tracker now rather than at the task sync's next pass. It only reads the
// tracker, so the box may offer it.

/**
 * The issue `text` names, to sync: a full key (`gh:owner/repo#12`, or `owner/repo#12`; found or not yet mirrored, in
 * the project of its repository, else the open one), or a found issue's `12`, `#12` or `repo#12`.
 */
export function keyToSync(
  text: string,
  context: CommandContext,
): { project: string; key: string } | undefined {
  const tasks = (context.found?.tasks ?? []).filter((task) => taskRepo(task.key));
  const bare = /^[1-9]\d*$/.test(text) ? `#${text}` : text;
  const query = taskRepo(`gh:${bare}`) ? `gh:${bare}` : bare;
  const lower = query.toLowerCase();
  const repo = taskRepo(query);
  if (repo) {
    const known = tasks.find((task) => task.key.toLowerCase() === lower);
    const project = known?.project ?? context.projectOfRepo?.(repo) ?? context.project;
    return project ? { project, key: known?.key ?? query } : undefined;
  }
  if (!query.includes("#")) return undefined;
  const named = tasks.filter(
    (task) => shortKey(task.key) === query || task.key.toLowerCase().endsWith(`/${lower}`),
  );
  const [only] = named;
  return named.length === 1 && only ? { project: only.project, key: only.key } : undefined;
}

export function syncItem(query: string, context: CommandContext): CommandItem[] {
  const { sync } = context;
  const target = sync && keyToSync(query, context);
  if (!target) return [];
  return [
    {
      id: `sync:${target.key}`,
      group: "Actions",
      label: "Sync from GitHub",
      detail: target.key,
      project: target.project,
      command: {
        commandType: "do",
        run: () => {
          sync(target.project, target.key);
        },
      },
    },
  ];
}
