import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect } from "react";

import { projectQuery } from "@/api/queries";

// A new project's first sync (docs/spec/task-mirror.md, The first sync): until the sync service has read its GitHub
// issues whole, every view of the Tasks tab says so, in place of its empty state or above the tasks already read
// (docs/spec/ui-tasks.md, Tasks). A project with fact's own tasks has none, so never says it.

/** Whether the project's first sync is still running; the Tasks tab provides it to each view. */
export const ReadingTasksContext = createContext(false);

export function useReadingTasksContext(): boolean {
  return useContext(ReadingTasksContext);
}

/**
 * Whether the project's first sync is still requested. While it runs each task it reads sends a hint, and so does the
 * project as it ends; the lists are then read once more at once, so the tab updates without a reload.
 */
export function useReadingTasks(project: string): boolean {
  const client = useQueryClient();
  const reading = useQuery(projectQuery(project)).data?.first_sync_requested === true;
  useEffect(() => {
    if (!reading) return;
    return () => {
      void client.invalidateQueries({ queryKey: ["tasks", project] }); // the first sync ended: what it read last
    };
  }, [client, project, reading]);
  return reading;
}
