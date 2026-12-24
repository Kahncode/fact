import { firstTasksQuery } from "@/api/task-list-queries";

/** The project's `limit` tasks closed last: Home's Finished (docs/spec/ui-home.md, Home). */
export function latestFinishedQuery(project: string, limit: number) {
  return firstTasksQuery(project, { scope: "closed" }, limit);
}
