import { Link, useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { canMarkReady, runNowBlocker, useMarkReady, useStartRun } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { usePageActions, type PageAction } from "@/lib/page-actions";

type TaskDetail = Schemas["TaskDetail"];

// A task page's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the Tasks page's rows have
// none, so a run starts only where the task is in view.

/** Run now and Mark ready, which the page's buttons and the header's command box share. */
function useTaskPageActions(project: string, task: TaskDetail) {
  const navigate = useNavigate();
  const start = useStartRun(project);
  const ready = useMarkReady(project);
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
  const markReady = () => {
    ready.mutate(task.key);
  };
  // The header's command box offers the same actions, while the buttons below are on.
  const actions: PageAction[] = [];
  if (!going && hint === undefined && !start.isPending) {
    actions.push({ id: "task:run-now", label: "Run now", detail: task.key, run: runNow });
  }
  if (canMarkReady(task) && !ready.isPending) {
    actions.push({ id: "task:mark-ready", label: "Mark ready", detail: task.key, run: markReady });
  }
  usePageActions(actions);
  return { start, ready, going, hint, runNow, markReady, error: start.error ?? ready.error };
}

/** A task page's actions, at the right of its header: Run now (Go to the run while one is going), Mark ready, Open in task tracker. */
export function TaskPageActions({ project, task }: { project: string; task: TaskDetail }) {
  const { start, ready, going, hint, runNow, markReady, error } = useTaskPageActions(project, task);
  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <div className="flex flex-wrap gap-2">
        {going ? (
          <Button asChild>
            <Link to="/projects/$project/runs/$runId" params={{ project, runId: going.id }}>
              <Icon name="runs" />
              Go to the run
            </Link>
          </Button>
        ) : (
          <Tooltip content={hint}>
            {/* a disabled button takes no pointer events: its focusable wrapper opens the tooltip */}
            <TooltipTarget>
              <Button disabled={hint !== undefined} pending={start.isPending} onClick={runNow}>
                Run now
              </Button>
            </TooltipTarget>
          </Tooltip>
        )}
        {canMarkReady(task) && (
          <Button variant="outline" pending={ready.isPending} onClick={markReady}>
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
      {hint && task.state !== "needs_human" && (
        <span className="text-sm text-muted-foreground">
          <LinkifiedText text={hint} project={project} />
        </span>
      )}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </div>
  );
}
