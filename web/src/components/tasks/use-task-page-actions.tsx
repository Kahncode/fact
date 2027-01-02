import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { canDrop, canMarkReady } from "@/api/task-queries";
import { OutsideSheet } from "@/components/header-actions";
import { AddToBenchmarks } from "@/components/improve/add-to-benchmarks";
import { DiscardDraftButton } from "@/components/plan/session-actions";
import { DropButton } from "@/components/tasks/drop-task";
import {
  MarkReadyButton,
  OpenChat,
  OpenRun,
  PlanButton,
  RunNowButton,
} from "@/components/tasks/task-actions";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { ActionError } from "@/components/ui/action-error";
import { hasDraft } from "@/lib/planning-draft";
import { isHumanTask } from "@/lib/task-labels";
import type { TaskStatusName } from "@/lib/task-states";
import { taskStatus } from "@/lib/task-status";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

/** The states of a task worked on with nobody asked anything: its chat is beside where its run is followed. */
const WORKING: ReadonlySet<TaskStatusName> = new Set(["running", "paused"]);

/**
 * A task page's actions, for its header (`DetailHeader`): `actions` the main one, Run now (or where its run going is
 * followed, else its chat going), else Plan; `second` the one other in view, Plan or Chat (Run now beside a chat going
 * on a task that can start, else that chat's run), else Mark ready; `more` the rest, behind `⋯`: Mark ready (a
 * scheduled task switched off too; Mark planned is the sidebar's Ready switch, as an issue's is), Add to benchmarks (when
 * the task's read says it can), Discard draft (confirmed) and Drop last (on an idea, a planned or a ready task, `canDrop`).
 * Each is `null` when there is none. The key above its title opens it in its tracker. `runNow` is the page's (`useRunNow`):
 * the header shows the form its button opens under itself (`RunNowForm`), as it does Drop's (`onDrop` opens it,
 * `DropForm`). None (nor Plan, nor Drop) is in the header's command box: it offers nothing that starts work
 * (`page-actions.ts`).
 */
export function useTaskPageActions({
  project,
  task,
  runNow,
  onDrop,
}: {
  project: string;
  task: TaskDetail;
  runNow: RunNow;
  onDrop: () => void;
}): { actions: ReactNode; second: ReactNode; more: ReactNode } {
  const { going } = runNow; // the run that works on it, whatever its chat does
  const chatRun = task.runs.find((run) => run.trigger === "plan" && run.status !== "finished");
  const quiet = !going && !chatRun;
  // An idea or a planned task cannot run yet: planning it further is the action, so it is the only call to action. A
  // human task never runs: no Run now, its Needs you card closes it, and Plan is its first action.
  const planned = (task.state === "planned" || task.state === "idea") && !task.schedule;
  const runs = !planned && !isHumanTask(task);
  const canStart = runs && task.state !== "needs_human" && task.state !== "closed";
  const plans = quiet && task.state !== "closed";
  const planFirst = plans && (planned || isHumanTask(task));
  const draft = plans && hasDraft(task);
  const plan = (primary: boolean) => <PlanButton project={project} task={task} primary={primary} />;
  const main = () => {
    if (going) return <OpenRun project={project} run={going} />;
    if (chatRun) return <OpenChat project={project} taskKey={task.key} />;
    return planFirst ? plan(planned || draft) : runs && <RunNowButton runNow={runNow} />;
  };
  const markReady = canMarkReady(task) && <MarkReadyButton project={project} taskKey={task.key} />;
  const second = () => {
    // at a gate, its card has the chat; in review, the PR has the person
    if (going) return WORKING.has(taskStatus(task).state) ? plan(false) : null;
    if (chatRun)
      return canStart ? (
        <RunNowButton runNow={runNow} variant="secondary" />
      ) : (
        <OpenRun project={project} run={chatRun} variant="secondary" />
      );
    return plans && !planFirst ? plan(draft) : markReady;
  };
  const actions = (
    <>
      {main()}
      <OutsideSheet>
        <ActionError error={runNow.start.error} className="basis-full lg:text-right" />
      </OutsideSheet>
    </>
  );
  const last = quiet && planFirst ? null : markReady;
  const more =
    last || task.can_benchmark || draft || canDrop(task) ? (
      <>
        {last}
        {task.can_benchmark && <AddToBenchmarks project={project} taskKey={task.key} />}
        {draft && <DiscardDraftButton project={project} taskKey={task.key} label="Discard draft" />}
        {canDrop(task) && <DropButton onClick={onDrop} />}
      </>
    ) : null;
  return { actions, second: second(), more };
}
