import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { taskQuery } from "@/api/task-queries";
import { RunNowButton } from "@/components/tasks/task-actions";
import { useRunNow } from "@/components/tasks/use-run-now";
import { usePageActions } from "@/lib/page-actions";

type Run = Schemas["RunDetail"];
type TaskDetail = Schemas["TaskDetail"];

// Run now on a failed run's page: the task page's button, the same rules (off, with why, while the task cannot start),
// offered where the failure is read. Only on the task's newest run: an older run's page is history.

function RunNow({ project, task }: { project: string; task: TaskDetail }) {
  const runNow = useRunNow(project, task);
  usePageActions(
    runNow.available
      ? [{ id: "task:run-now", label: "Run now", detail: task.key, run: runNow.runNow }]
      : [],
  );
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap gap-2">
        <RunNowButton runNow={runNow} />
      </div>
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
