import { useInfiniteQuery } from "@tanstack/react-query";

import { loadedTasks, taskPagesQuery, type QueueGroup } from "@/api/task-list-queries";
import { DataTable } from "@/components/data-table";
import { LoadMore } from "@/components/load-more";
import { ErrorState, Loading } from "@/components/states";
import { Group } from "@/components/tasks/queue-group";
import { taskColumns } from "@/components/tasks/task-columns";
import { HELD_TITLES, type HeldGroup } from "@/lib/queue-groups";

// The Queue view's held tasks: one table, a heading row per what holds the task itself, each group with its count and
// loading its own next page as its end scrolls into view.

type Counts = ReadonlyMap<QueueGroup, number>;

/** One held group's pages, asked for only when the queue counts a task in it. */
function useHeldGroup(project: string, group: HeldGroup, counts: Counts) {
  const count = counts.get(group) ?? 0;
  const pages = useInfiniteQuery({
    ...taskPagesQuery(project, { queue_group: group }),
    enabled: count > 0,
  });
  return {
    title: HELD_TITLES[group],
    count,
    pages,
    tasks: count > 0 ? loadedTasks(pages.data) : [],
  };
}

/** The held groups with a task, in the order a person can act on them first. */
function useHeldGroups(project: string, counts: Counts) {
  return [
    useHeldGroup(project, "needs_you", counts),
    useHeldGroup(project, "waiting", counts),
    useHeldGroup(project, "open_sub_issues", counts),
    useHeldGroup(project, "parent_not_ready", counts),
    useHeldGroup(project, "chat_open", counts),
    useHeldGroup(project, "budget", counts),
    useHeldGroup(project, "incompatible", counts),
    useHeldGroup(project, "factory", counts),
    useHeldGroup(project, "not_started", counts),
  ].filter((held) => held.count > 0);
}

export function TasksHeld({ project, counts }: { project: string; counts: Counts }) {
  const groups = useHeldGroups(project, counts);
  if (groups.length === 0) return null;
  const rows = groups.flatMap(({ tasks }) => tasks);
  const titles = new Map(groups.flatMap(({ title, tasks }) => tasks.map((t) => [t.key, title])));
  const failed = groups.filter(({ pages }) => pages.isError && !pages.data);
  return (
    <Group title="Held" icon="held" count={groups.reduce((sum, { count }) => sum + count, 0)}>
      {groups.some(({ pages }) => pages.isPending) && <Loading label="Loading the tasks…" />}
      {failed.length > 0 && (
        <ErrorState
          message="Could not load the tasks"
          error={failed[0]?.pages.error}
          onRetry={() => {
            for (const { pages } of failed) void pages.refetch();
          }}
        />
      )}
      {rows.length > 0 && (
        <DataTable
          label="Held"
          columns={taskColumns(project)}
          group={(task) => titles.get(task.key) ?? ""}
          groups={groups.map(({ title }) => title)}
          groupPages={
            new Map(
              groups.map(({ title, count, pages }) => [
                title,
                { count, end: pages.hasNextPage && <LoadMore pages={pages} /> },
              ]),
            )
          }
          rows={rows}
          rowKey={(task) => task.key}
          rowProps={(task) => ({ "data-task": task.key })}
          linked
          minWidth="min-w-[56rem]"
        />
      )}
    </Group>
  );
}
