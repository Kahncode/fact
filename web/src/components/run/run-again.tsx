import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { taskQuery } from "@/api/task-queries";
import { RunNowForm } from "@/components/tasks/run-now-form";
import { RunNowButton } from "@/components/tasks/task-actions";
import { useRunNow } from "@/components/tasks/use-run-now";

type Run = Schemas["RunDetail"];
type TaskDetail = Schemas["TaskDetail"];

// Run now on a failed run's page: the task page's button and form, the same rules (off, with why, while the task cannot
// start), offered where the failure is read. Only on the task's newest run: an older run's page is history. Never in the
// header's command box (`page-actions.ts`).

function RunNow({ project, task }: { project: string; task: TaskDetail }) {
  const runNow = useRunNow(project, task);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <RunNowButton runNow={runNow} />
      </div>
      <RunNowForm runNow={runNow} />
      {runNow.start.error && (
        <p role="alert" className="text-sm text-status-failed">
          {runNow.start.error.message}
        </p>
      )}
    </div>
  );
}

export function RunAgain({ run, project }: { run: Run; project: string | undefined }) {
  const failed = run.status === "finished" && run.outcome === "failed";
  const task = useQuery({
    ...taskQuery(project ?? "", run.task_key),
    enabled: failed && Boolean(project),
  }).data;
  if (!failed || !project || task?.runs[0]?.id !== run.id) return null;
  return <RunNow project={project} task={task} />;
}
