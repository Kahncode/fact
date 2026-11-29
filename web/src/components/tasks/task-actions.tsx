import { Link, useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import {
  canMarkReady,
  canRunNow,
  runNowBlocker,
  useMarkReady,
  useStartRun,
  type Task,
} from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

type TaskDetail = Schemas["TaskDetail"];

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

/** A task page's actions, at the right of its header: Run now (Go to the run while one is going), Mark ready, Open in task tracker. */
export function TaskPageActions({ project, task }: { project: string; task: TaskDetail }) {
  const navigate = useNavigate();
  const start = useStartRun(project);
  const ready = useMarkReady(project);
  const going = task.runs.find((run) => run.status !== "finished");
  const error = start.error ?? ready.error;
  const hint = going ? undefined : runNowBlocker(task);
  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <div className="flex flex-wrap gap-2">
        {going ? (
          <Button asChild>
            <Link to="/$project/runs/$runId" params={{ project, runId: going.id }}>
              <Icon name="runs" />
              Go to the run
            </Link>
          </Button>
        ) : (
          <Tooltip content={hint}>
            {/* a disabled button takes no pointer events: its focusable wrapper opens the tooltip */}
            <TooltipTarget>
              <Button
                disabled={hint !== undefined || start.isPending}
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
            </TooltipTarget>
          </Tooltip>
        )}
        {canMarkReady(task) && (
          <Button
            variant="outline"
            disabled={ready.isPending}
            onClick={() => {
              ready.mutate(task.key);
            }}
          >
            Mark ready
          </Button>
        )}
        {task.url && (
          <Button variant="outline" asChild>
            <a href={task.url} target="_blank" rel="noreferrer">
              Open in task tracker
              <Icon name="external" />
            </a>
          </Button>
        )}
      </div>
      {hint && <span className="text-sm text-muted-foreground">{hint}</span>}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </div>
  );
}
