import { useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { runNowBlocker, useStartRun } from "@/api/task-queries";

type TaskDetail = Schemas["TaskDetail"];

// Run now on a task (`RunNowButton`), on its page and on its failed run's page.

/** Run now on `task`: start it, then open the new run's page; why it cannot (`hint`), and its run going if any. */
export function useRunNow(project: string, task: TaskDetail) {
  const navigate = useNavigate();
  const start = useStartRun(project);
  const going = task.runs.find((run) => run.status !== "finished");
  const hint = going ? undefined : runNowBlocker(task);
  const runNow = () => {
    start.mutate(task.key, {
      onSuccess: (started) =>
        void navigate({
          to: "/projects/$project/runs/$runId",
          params: { project, runId: started.run_id },
        }),
    });
  };
  const available = !going && hint === undefined && !start.isPending;
  return { start, going, hint, runNow, available };
}
