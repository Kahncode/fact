import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect } from "react";

import { projectQuery } from "@/api/queries";

// A new project's first sync (docs/spec/task-mirror.md, The first sync): until the sync service has read its GitHub
// issues whole, every view of the Tasks tab says so, in place of its empty state or above the tasks already read
// (docs/spec/ui-tasks.md, Tasks). A project with fact's own tasks has none, so never says it.

/** How often the tab asks again while the first sync runs: the tasks it has read show as they come. */
export const READING_POLL_MS = 5_000;

/** Whether the project's first sync is still running; the Tasks tab provides it to each view. */
export const ReadingTasksContext = createContext(false);

export function useReadingTasksContext(): boolean {
  return useContext(ReadingTasksContext);
}

/**
 * Whether the project's first sync is still requested. While it is, the project and its task lists are read again
 * every `READING_POLL_MS`; once it ends the lists are read once more, so the tab updates without a reload.
 */
export function useReadingTasks(project: string): boolean {
  const client = useQueryClient();
  const reading =
    useQuery({
      ...projectQuery(project),
      refetchInterval: (query) =>
        query.state.data?.first_sync_requested ? READING_POLL_MS : false,
    }).data?.first_sync_requested === true;
  useEffect(() => {
    if (!reading) return;
    const refetch = () => void client.invalidateQueries({ queryKey: ["tasks", project] });
    const timer = setInterval(refetch, READING_POLL_MS);
    return () => {
      clearInterval(timer);
      refetch(); // the first sync ended: what it read last
    };
  }, [client, project, reading]);
  return reading;
}
