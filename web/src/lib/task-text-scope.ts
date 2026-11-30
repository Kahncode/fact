import { createContext, useContext } from "react";

import { taskRepo } from "@/lib/task-key";

// Where text that may name tasks is shown: the project its task keys link into and its task repository, for
// `owner/repo#12` to read as a key. A page about one task (a run's, an inbox item's) sets it from that task's key.

export interface TaskTextScope {
  project?: string | undefined;
  /** The project's task repository, `owner/repo`; known from an issue's key. */
  repo?: string | undefined;
}

export const TaskTextScopeContext = createContext<TaskTextScope>({});

/** The scope of a page about the task `taskKey` in `project`. */
export function scopeOf(
  project: string | undefined,
  taskKey: string | null | undefined,
): TaskTextScope {
  return { project, repo: taskRepo(taskKey) };
}

export function useTaskTextScope(): TaskTextScope {
  return useContext(TaskTextScopeContext);
}
