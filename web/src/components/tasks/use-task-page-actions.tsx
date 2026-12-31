import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { canDrop, canMarkReady } from "@/api/task-queries";
import { OutsideSheet } from "@/components/header-actions";
import { AddToBenchmarks } from "@/components/improve/add-to-benchmarks";
import { DiscardDraftButton } from "@/components/plan/session-actions";
import { DropButton } from "@/components/tasks/drop-task";
import {
  GoingRun,
  MarkReadyButton,
  PlanButton,
  RunNowButton,
} from "@/components/tasks/task-actions";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { ActionError } from "@/components/ui/action-error";
import { hasDraft } from "@/lib/planning-draft";
import { isHumanTask } from "@/lib/task-labels";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

/**
 * A task page's actions, for its header (`DetailHeader`): `actions` the main one, Run now (or where its run going is
 * followed), else Plan; `second` the one other in view, Plan, else Mark ready; `more` the rest, behind `⋯`: Mark ready (a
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
  const { going } = runNow;
  // An idea or a planned task cannot run yet: planning it further is the action, so it is the only call to action. A
  // human task never runs: no Run now, its Needs you card closes it, and Plan is its first action.
  const planned = !going && (task.state === "planned" || task.state === "idea") && !task.schedule;
  const plans = !going && task.state !== "closed";
  const planFirst = plans && (planned || isHumanTask(task));
  const plan = <PlanButton project={project} task={task} primary={planned} />;
  const actions = (
    <>
      {going ? (
        <GoingRun project={project} task={task} run={going} />
      ) : (
        !planned && !isHumanTask(task) && <RunNowButton runNow={runNow} />
      )}
      {planFirst && plan}
      <OutsideSheet>
        <ActionError error={runNow.start.error} className="basis-full lg:text-right" />
      </OutsideSheet>
    </>
  );
  const markReady = canMarkReady(task) && <MarkReadyButton project={project} taskKey={task.key} />;
  // a run going has its own links in view
  const second = plans && !planFirst ? plan : going ? null : markReady;
  const last = second === markReady ? null : markReady;
  const draft = plans && hasDraft(task);
  const more =
    last || task.can_benchmark || draft || canDrop(task) ? (
      <>
        {last}
        {task.can_benchmark && <AddToBenchmarks project={project} taskKey={task.key} />}
        {draft && <DiscardDraftButton project={project} taskKey={task.key} label="Discard draft" />}
        {canDrop(task) && <DropButton onClick={onDrop} />}
      </>
    ) : null;
  return { actions, second, more };
}
