import { useNavigate } from "@tanstack/react-router";

import { canMarkReady, canRunNow, useMarkReady, useStartRun, type Task } from "@/api/task-queries";
import { Button } from "@/components/ui/button";

// The two actions that matter at fact's level, on each row and on the task's page
// (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): Run now opens the run it started.

function runNowHint(task: Task): string | undefined {
  if (canRunNow(task)) return undefined;
  if (task.state === "running") return "A run of this task is going";
  if (task.blocked_by.length > 0) return `Waits on ${task.blocked_by.join(", ")}`;
  return "Mark the task ready first";
}

export function TaskActions({
  project,
  task,
  detailed = false,
}: {
  project: string;
  task: Task;
  /** On the task's page: larger buttons, and why Run now is off. */
  detailed?: boolean;
}) {
  const size = detailed ? "default" : "sm";
  const hint = detailed ? runNowHint(task) : undefined;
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
        {hint && <span className="text-sm text-muted-foreground">{hint}</span>}
      </div>
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </div>
  );
}
