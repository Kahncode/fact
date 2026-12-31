// The names of the answers a person gives, once, for the Needs you card and the chat that talks it through
// (docs/spec/ui-chats.md, An answer): a gate's by what it needs, a choice's two buttons, Stop, and a held task's.

import type { Schemas } from "@/api/client";
import type { IconName } from "@/lib/icons";
import type { AnswerAction, TaskAnswer } from "@/lib/proposal";

export interface AnswerWord {
  label: string;
  icon: IconName;
}

/** The button of a gate that needs something; `besideSend` is its icon next to the composer's Send, which has `send`'s. */
export const GATE_WORDS: Record<Schemas["HumanNeed"], AnswerWord & { besideSend?: IconName }> = {
  action: { label: "Done", icon: "done" },
  instruction: { label: "Answer", icon: "send", besideSend: "done" },
  retry: { label: "Try again", icon: "retry" },
};

/** The names a gate's workflow gave its two buttons; none: Approve and Decline. */
export interface ChoiceLabels {
  approve_label?: string | null | undefined;
  decline_label?: string | null | undefined;
}

export function choiceWords(labels: ChoiceLabels | undefined) {
  return {
    approve: { label: labels?.approve_label ?? "Approve", icon: "approve" },
    reject: { label: labels?.decline_label ?? "Decline", icon: "decline" },
  } as const satisfies Record<string, AnswerWord>;
}

/** Stop, as a gate's card says it, and as a chat that agreed to give up does. */
export const STOP_WORDS = { label: "Stop", inChat: "Stop the run", icon: "stop" } as const;

/** A held task's answers; `step` is what its row in a chat's conversation says. */
export const TASK_WORDS: Record<AnswerAction, AnswerWord & { step: string }> = {
  reschedule: { label: "Reschedule", icon: "retry", step: "Reschedule the task" },
  done: { label: "Done", icon: "done", step: "Mark the task done" },
  drop: { label: "Drop", icon: "drop", step: "Drop the task" },
};

/** A held task's answer, as its heading: what the agent proposes to do. */
export function answerTitle(answer: TaskAnswer): string {
  return `Answer: ${TASK_WORDS[answer.action].label}`;
}
