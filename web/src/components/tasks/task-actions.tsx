import { Link, useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { usePlanTask } from "@/api/planning-queries";
import { canMarkReady, useMarkReady } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { useRunNow } from "@/components/tasks/use-run-now";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

// A task page's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the Tasks page's rows have
// none, so a run starts only where the task is in view: its page, and a failed run's page (`RunNowButton`).

/** The Run now button, off with why in its tooltip while the task cannot start. */
export function RunNowButton({ runNow }: { runNow: RunNow }) {
  const { hint, start } = runNow;
  return (
    <Tooltip content={hint}>
      {/* a disabled button takes no pointer events: its focusable wrapper opens the tooltip */}
      <TooltipTarget>
        <Button disabled={hint !== undefined} pending={start.isPending} onClick={runNow.runNow}>
          <Icon name="start" />
          Run now
        </Button>
      </TooltipTarget>
    </Tooltip>
  );
}

/** Run now and Mark ready. Neither (nor Plan) is in the header's command box: it offers nothing that starts work (`page-actions.ts`). */
function useTaskPageActions(project: string, task: TaskDetail) {
  const runNow = useRunNow(project, task);
  const ready = useMarkReady(project);
  const markReady = () => {
    ready.mutate(task.key);
  };
  return { runNow, ready, markReady, error: runNow.start.error ?? ready.error };
}

/** Plan: start the project's planning workflow on the task, then open its planning view. Off while a run goes. */
function PlanButton({ project, task }: { project: string; task: TaskDetail }) {
  const navigate = useNavigate();
  const plan = usePlanTask(project);
  return (
    <>
      <Button
        variant="secondary"
        pending={plan.isPending}
        onClick={() => {
          plan.mutate(task.key, {
            onSuccess: () =>
              void navigate({
                to: "/projects/$project/tasks/$key/plan",
                params: { project, key: task.key },
              }),
          });
        }}
      >
        <Icon name="ai" />
        Plan
      </Button>
      {plan.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          {plan.error.message}
        </p>
      )}
    </>
  );
}

/** Where the run going is followed: a planning run's planning view, any other run's page. */
function GoingRun({
  project,
  task,
  run,
}: {
  project: string;
  task: TaskDetail;
  run: { id: string };
}) {
  const planning = task.runs.some((each) => each.id === run.id && each.trigger === "plan");
  return (
    <Button asChild>
      {planning ? (
        <Link to="/projects/$project/tasks/$key/plan" params={{ project, key: task.key }}>
          <Icon name="ai" />
          Open the planning view
        </Link>
      ) : (
        <Link to="/projects/$project/runs/$runId" params={{ project, runId: run.id }}>
          <Icon name="runs" />
          Go to the run
        </Link>
      )}
    </Button>
  );
}

/**
 * A task page's actions, at the right of its header: Run now (or where its run going is followed), Plan, Mark ready,
 * Open in task tracker.
 */
export function TaskPageActions({ project, task }: { project: string; task: TaskDetail }) {
  const { runNow, ready, markReady, error } = useTaskPageActions(project, task);
  const { going, hint } = runNow;
  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <div className="flex flex-wrap gap-2">
        {going ? (
          <GoingRun project={project} task={task} run={going} />
        ) : (
          <RunNowButton runNow={runNow} />
        )}
        {!going && task.state !== "closed" && <PlanButton project={project} task={task} />}
        {canMarkReady(task) && (
          <Button variant="secondary" pending={ready.isPending} onClick={markReady}>
            <Icon name="ready" />
            Mark ready
          </Button>
        )}
        {task.url && (
          <Button variant="secondary" asChild>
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
