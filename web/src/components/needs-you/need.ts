import { createContext } from "react";

import type { Schemas } from "@/api/client";
import { needOfItem, type Notification, type NotificationType } from "@/components/inbox/model";

// What a task or run needs from a person (`TaskNeeds`: its newest open inbox item asking for something), the one input
// of the Needs you card wherever it shows.

export type Need = Omit<Schemas["TaskNeeds"], "notification_type"> & {
  /** Any text: an inbox item's may be one fact no longer has. */
  notification_type: string;
  /** A refused version's: whose problem it is (an inbox item's `refusal`). */
  refusal?: Schemas["Refusal"] | null;
  /** Its notification's key: a factory problem's cause and subject. */
  dedupe_key?: string;
};

const PROBLEMS: readonly NotificationType[] = [
  "no_runner",
  "runner_problem",
  "pool_paused",
  "project_paused",
  "budget_reached",
  "default_branch_red",
];

/** The notification types of a project problem with a card of their own (a refusal's is `RefusalCard`). */
export const PROBLEM_TYPES: ReadonlySet<string> = new Set(PROBLEMS);

/** The notification types whose message their Needs you card shows as it was sent (the others write their own). */
export const MESSAGE_IN_CARD: ReadonlySet<string> = new Set<NotificationType>([
  "error",
  ...PROBLEMS,
]);

/** The need a Needs you card is about, for its message, its icon and its line's first words (`NeedsYou` provides it). */
export const NeedContext = createContext<
  Pick<Need, "notification_type" | "human_need" | "run_id" | "body"> | undefined
>(undefined);

/** An inbox item as a need. */
export function needOf(item: Notification): Need {
  return {
    notification_id: item.id,
    run_id: item.run_id ?? null,
    notification_type: item.notification_type,
    title: item.title,
    body: item.body,
    task_key: item.task_key ?? null,
    link: item.link ?? null,
    gate_id: item.gate_id ?? null,
    held_reason: item.held_reason ?? null,
    review_reasons: item.review_reasons ?? null,
    refusal: item.refusal ?? null,
    dedupe_key: item.dedupe_key,
    // a gate's as the API says it (none: a choice, its buttons named below); a hold's from what held it, as the API reads it
    human_need:
      item.notification_type === "gate_waiting"
        ? (item.human_need ?? null)
        : (needOfItem(item) ?? null),
    approve_label: item.approve_label ?? null,
    decline_label: item.decline_label ?? null,
    options: item.options ?? null,
  };
}

/** A task held with no inbox item saying so (the label added before fact noticed): a person's action, Done. */
export function heldNeed(taskKey: string): Need {
  return {
    notification_id: 0,
    run_id: null,
    notification_type: "task_held",
    title: "",
    body: "",
    task_key: taskKey,
    link: null,
    gate_id: null,
    human_need: "action",
  };
}

/** Whether `step` waits on what the run needs: its own gate, or a wait no one answers in fact (a review). */
export function waitsOnNeed(run: Schemas["RunDetail"], step: Schemas["StepOut"]): boolean {
  const { needs } = run;
  if (!needs || step.executor !== "gate" || step.status !== "waiting") return false;
  return needs.notification_type === "gate_waiting"
    ? needs.gate_id === step.outputs?.gate_id
    : true;
}

/** The attempt a run failed at: its last finished step that did not pass. */
export function failedStep(run: Schemas["RunDetail"] | undefined): string | undefined {
  return run?.steps.findLast((step) => step.status === "finished" && step.outcome !== "passed")?.id;
}
