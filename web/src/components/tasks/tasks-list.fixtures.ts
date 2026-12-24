import type { Schemas } from "@/api/client";
import { TASKS_PAGE } from "@/api/task-list-queries";
import { task, taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

type Groups = Partial<Record<Schemas["QueueGroup"], Schemas["TaskOut"][]>>;

/** Serve the queue as the API does: each group counted, and its tasks a page at a time; return what was asked. */
export function serveQueue(
  groups: Groups,
  summary: Partial<Schemas["QueueSummary"]> = {},
): string[] {
  const asked: string[] = [];
  const counts = Object.entries(groups).map(([group, tasks]) => ({
    group: group as Schemas["QueueGroup"],
    count: tasks.filter((each) => each.optimistic_position == null || group !== "next").length,
  }));
  server.use(
    http.get("/api/v1/projects/{project}/task-queue", ({ response }) =>
      response(200).json({
        groups: counts,
        optimistic: (groups.next ?? []).filter((each) => each.optimistic_position != null).length,
        open_tasks: counts.reduce((sum, { count }) => sum + count, 0),
        ...summary,
      }),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ query, response }) => {
      const offset = Number(query.get("offset") ?? 0);
      const group = query.get("queue_group") ?? "";
      asked.push(`${group} ${String(offset)}`);
      const all = groups[group as Schemas["QueueGroup"]] ?? [];
      return response(200).json(taskPage(all.slice(offset, offset + TASKS_PAGE), all.length));
    }),
  );
  return asked;
}

/** `count` tasks numbered from `from`, each with `fields`. */
export function manyTasks(count: number, from = 1, fields: Partial<Schemas["TaskOut"]> = {}) {
  return Array.from({ length: count }, (_, at) => {
    const id = String(from + at);
    return task({ key: `gh:acme/app#${id}`, id, title: `Task ${id}`, position: null, ...fields });
  });
}
