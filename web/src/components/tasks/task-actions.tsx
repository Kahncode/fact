import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { useMarkReady } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { OutsideSheet } from "@/components/header-actions";
import { DiscardButton } from "@/components/plan/session-actions";
import { usePlan } from "@/components/tasks/use-plan";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import { hasDraft, planLabel } from "@/lib/planning-draft";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

// A task page's actions (docs/spec/ui-tasks.md, Task detail: Tasks): the Tasks page's rows have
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
 * Plan (Chat once the task is past `Planned`, `planLabel`): start the project's planning workflow on the task, then
 * open its chat. Off while a run goes. While
 * the task holds a draft it reads Open draft (its chat), with Discard draft (confirmed) beside it.
 */
export function PlanButton({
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
          start(task.key, draft);
        }}
      >
        <Icon name="ai" />
        {planLabel(task)}
      </Button>
      {draft && <DiscardButton project={project} taskKey={task.key} label="Discard draft" />}
      {plan.error && (
        <OutsideSheet>
          <p role="alert" className="basis-full text-sm text-status-failed">
            {plan.error.message}
          </p>
        </OutsideSheet>
      )}
    </>
  );
}

/** Where the run going is followed: a planning run's chat with its page beside it, any other run's page. */
export function GoingRun({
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
        <Link to="/projects/$project/chats/$key" params={{ project, key: task.key }}>
          <Icon name="ai" />
          Open chat
        </Link>
      </Button>
      <Button variant="secondary" asChild>
        {openRun}
      </Button>
    </>
  );
}

/** An action's error, on a line of its own under the buttons (outside the `⋯` sheet, `OutsideSheet`). */
export function ActionError({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <OutsideSheet>
      <p role="alert" className="basis-full text-sm text-status-failed lg:text-right">
        {error.message}
      </p>
    </OutsideSheet>
  );
}

/** Mark ready: the task joins the scheduler's queue; its error under the buttons. */
export function MarkReadyButton({ project, taskKey }: { project: string; taskKey: string }) {
  const ready = useMarkReady(project);
  return (
    <>
      <Button
        writes
        variant="secondary"
        pending={ready.isPending}
        onClick={() => {
          ready.mutate(taskKey);
        }}
      >
        <Icon name="ready" />
        Mark ready
      </Button>
      <ActionError error={ready.error} />
    </>
  );
}
