import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useStartRun } from "@/api/task-queries";

type TaskDetail = Schemas["TaskDetail"];

// Run now on a task (`RunNowButton`), on its page and on its failed run's page: the button opens its form under the
// header (`RunNowForm`), whose Start (or Enter) starts the run with the optional instructions for it.

/**
 * Run now on `task`: `runNow` opens the form, `begin` starts the run, then opens its page; why it cannot (`hint`),
 * and its work run going if any.
 */
export function useRunNow(project: string, task: TaskDetail) {
  const navigate = useNavigate();
  const start = useStartRun(project);
  const [open, setOpen] = useState(false);
  // a chat open on the task holds no person's start back
  const going = task.runs.find((run) => run.status !== "finished" && run.trigger !== "plan");
  // the API says whether a person may start it, in the words `POST /runs` refuses with
  const hint = going ? undefined : (task.run_now_refusal ?? undefined);
  const runNow = () => {
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    start.reset();
  };
  const begin = (instructions: string) => {
    start.mutate(
      { taskKey: task.key, instructions: instructions.trim() },
      {
        onSuccess: (started) =>
          void navigate({
            to: "/projects/$project/runs/$runId",
            params: { project, runId: started.run_id },
          }),
      },
    );
  };
  const available = !going && hint === undefined && !start.isPending;
  return { start, going, hint, runNow, open: open && !going, close, begin, available };
}
