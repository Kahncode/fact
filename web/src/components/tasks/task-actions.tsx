import { useNavigate } from "@tanstack/react-router";

import { canMarkReady, canRunNow, useMarkReady, useStartRun, type Task } from "@/api/task-queries";
import { Button } from "@/components/ui/button";

// The two actions that matter at fact's level, on each row of the Tasks page (the task's page has its own, with its
// primary action; docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): Run now opens the run it started.

export function TaskActions({ project, task }: { project: string; task: Task }) {
  const size = "sm";
  const navigate = useNavigate();
  const start = useStartRun(project);
  const ready = useMarkReady(project);
  const error = start.error ?? ready.error;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size={size}
          disabled={!canRunNow(task) || start.isPending}
          onClick={() => {
            start.mutate(task.key, {
              onSuccess: (started) =>
                void navigate({
                  to: "/$project/runs/$runId",
                  params: { project, runId: started.run_id },
                }),
            });
          }}
        >
          Run now
        </Button>
        {canMarkReady(task) && (
          <Button
            size={size}
            variant="outline"
            disabled={ready.isPending}
            onClick={() => {
              ready.mutate(task.key);
            }}
          >
            Mark ready
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </div>
  );
}
