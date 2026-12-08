import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { canDrop, canMarkReady, useMarkReady } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { DiscardButton } from "@/components/plan/session-actions";
import { DropButton } from "@/components/tasks/drop-task";
import { usePlan } from "@/components/tasks/use-plan";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import { hasDraft } from "@/lib/planning-draft";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

// A task page's actions (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the Tasks page's rows have
// none, so a run starts only where the task is in view: its page, and a failed run's page (`RunNowButton`).

/** The Run now button, off with why in its tooltip while the task cannot start; it opens Run now's form. */
export function RunNowButton({ runNow }: { runNow: RunNow }) {
  const { hint, start } = runNow;
  const button = (
    <Button writes disabled={hint !== undefined} pending={start.isPending} onClick={runNow.runNow}>
      <Icon name="start" />
      Run now
    </Button>
  );
  // a public view's button says so itself; else why it cannot start, if it cannot
  if (useReadOnly()) return button;
  return (
    <Tooltip content={hint}>
      {/* a disabled button takes no pointer events: its focusable wrapper opens the tooltip */}
      <TooltipTarget>{button}</TooltipTarget>
    </Tooltip>
  );
}

/**
 * Run now and Mark ready (a scheduled task switched off too; Mark planned is the sidebar's Ready switch, as an issue's
 * is). None (nor Plan) is in the header's command box: it offers nothing that starts work (`page-actions.ts`).
 */
function useTaskPageActions(project: string, task: TaskDetail, runNow: RunNow) {
  const ready = useMarkReady(project);
  const markReady = () => {
    ready.mutate(task.key);
  };
  const error = runNow.start.error ?? ready.error;
  return { runNow, ready, markReady, error };
}

/**
 * Plan: start the project's planning workflow on the task, then open its planning view. Off while a run goes. While
 * the task holds a draft it reads Resume planning, with Discard draft (confirmed) beside it.
 */
function PlanButton({
  project,
  task,
  primary,
}: {
  project: string;
  task: TaskDetail;
  primary: boolean;
}) {
  const { plan, start } = usePlan(project);
  const draft = hasDraft(task);
  return (
    <>
      <Button
        writes
        variant={primary || draft ? "default" : "secondary"}
        pending={plan.isPending}
        onClick={() => {
          start(task.key);
        }}
      >
        <Icon name="ai" />
        {draft ? "Resume planning" : "Plan"}
      </Button>
      {draft && <DiscardButton project={project} taskKey={task.key} label="Discard draft" />}
      {plan.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          {plan.error.message}
        </p>
      )}
    </>
  );
}

/** Where the run going is followed: a planning run's planning view with its page beside it, any other run's page. */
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
  const openRun = (
    <Link to="/projects/$project/runs/$runId" params={{ project, runId: run.id }}>
      <Icon name="runs" />
      Open the run
    </Link>
  );
  if (!planning) return <Button asChild>{openRun}</Button>;
  return (
    <>
      <Button asChild>
        <Link to="/projects/$project/tasks/$key/plan" params={{ project, key: task.key }}>
          <Icon name="ai" />
          Open the planning view
        </Link>
      </Button>
      <Button variant="secondary" asChild>
        {openRun}
      </Button>
    </>
  );
}

/**
 * A task page's actions, at the right of its header: Run now (or where its run going is followed), Plan, Mark ready,
 * Drop (on an idea, a planned or a ready task, `canDrop`), Open in task tracker. Run now stays on a scheduled task
 * switched off. `runNow` is the page's (`useRunNow`): the header shows the form its button opens under itself
 * (`RunNowForm`), as it does Drop's (`onDrop` opens it, `DropForm`). Drop is not in the command box either.
 */
export function TaskPageActions({
  project,
  task,
  runNow: pageRunNow,
  onDrop,
}: {
  project: string;
  task: TaskDetail;
  runNow: RunNow;
  onDrop: () => void;
}) {
  const { runNow, ready, markReady, error } = useTaskPageActions(project, task, pageRunNow);
  const { going } = runNow;
  // An idea or a planned task cannot run yet: planning it further is the action, so it is the only call to action.
  const planned = !going && (task.state === "planned" || task.state === "idea") && !task.schedule;
  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <div className="flex flex-wrap gap-2">
        {going ? (
          <GoingRun project={project} task={task} run={going} />
        ) : (
          !planned && <RunNowButton runNow={runNow} />
        )}
        {!going && task.state !== "closed" && (
          <PlanButton project={project} task={task} primary={planned} />
        )}
        {canMarkReady(task) && (
          <Button writes variant="secondary" pending={ready.isPending} onClick={markReady}>
            <Icon name="ready" />
            Mark ready
          </Button>
        )}
        {canDrop(task) && <DropButton onClick={onDrop} />}
        {task.url && (
          <Button variant="secondary" asChild>
            <a href={task.url} target="_blank" rel="noreferrer">
              Open in task tracker
              <Icon name="external" />
            </a>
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
