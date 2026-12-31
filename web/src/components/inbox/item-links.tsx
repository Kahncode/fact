import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { stageOf } from "@/components/inbox/item-stage";
import { gateStage, type Notification, type RunDetail } from "@/components/inbox/model";
import { PullRequestLink, TaskLink } from "@/components/links";
import { failedStep } from "@/components/needs-you/need";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";
import { runState, runStatus } from "@/lib/run-status";
import { shortKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

/** The key as short as it says which project's it is: `atlas#231`; an internal task's names its project already. */
function keyLabel(project: string, taskKey: string): string {
  const short = shortKey(taskKey);
  return short.startsWith("#") ? `${project}${short}` : short;
}

/** The step a run link opens at: the item's own, the failed one of a failed run, a question's gate, else the latest. */
function stepOf(item: Notification, run: RunDetail | undefined): string | undefined {
  if (item.step_id) return item.step_id;
  if (item.notification_type === "run_failed") return failedStep(run)?.id;
  const at = item.gate_id ? gateStage(item.gate_id) : undefined;
  const steps = run?.steps ?? [];
  const gateStep = at
    ? steps.findLast((s) => s.stage_id === at.stage && s.attempt === at.attempt)
    : undefined;
  return (gateStep ?? steps.at(-1))?.id;
}

/**
 * The item's links, under its title, small and on one line that wraps: the task's key (`taskKey`, on a narrow window,
 * where the task's part repeats neither its title nor its key), its run (where it stands, opening at the step the item
 * is about) and each PR, on every item that has any, asking or informing.
 */
export function ItemLinks({
  item,
  run,
  project,
  taskKey,
}: {
  item: Notification;
  run: RunDetail | undefined;
  project: string;
  taskKey?: string | undefined;
}) {
  if (!taskKey && !item.run_id) return null;
  const step = stepOf(item, run);
  const prs = run?.prs ?? [];
  const repos = new Set(prs.map((pr) => pr.repo));
  const at = run && run.status !== "finished" ? stageOf(item, run) : undefined;
  return (
    <ul aria-label="Task, run and pull requests" className="flex flex-wrap items-center gap-2">
      {taskKey && (
        <li className={cn(CARD, "max-w-full px-2 py-1")}>
          <TaskLink project={project} taskKey={taskKey} label={keyLabel(project, taskKey)} />
        </li>
      )}
      {item.run_id && (
        <li className={cn(CARD, "px-2 py-1")}>
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: item.run_id }}
            search={step ? { step } : {}}
            className="inline-flex items-center gap-1.5 text-sm text-ink hover:underline"
          >
            {run ? <StatusDot status={runStatus(run)} /> : <Icon name="runs" />}
            Run
            {run && (
              <span className="text-ink-muted">
                · {runState(run).toLowerCase()}
                {at && ` at ${at.label}`}
              </span>
            )}
          </Link>
        </li>
      )}
      {prs.map((pr) => (
        <li key={pr.url} className={cn(CARD, "px-2 py-1")}>
          <PullRequestLink pr={pr} withRepo={repos.size > 1} />
        </li>
      ))}
    </ul>
  );
}
