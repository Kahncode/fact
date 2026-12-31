import { useState } from "react";

import { LIMITS } from "@/api/limits";
import { useDropTask, useReleaseTask } from "@/api/task-queries";
import { useStoredAnswer, type KeptAnswer } from "@/components/plan/use-stored-answer";
import type { AnswerAction, Proposal, TaskAnswer } from "@/lib/proposal";

// A chat's answer for its task (docs/spec/planning-sessions.md, An answer): its instructions as the person
// edits them (`useStoredAnswer`), and the answer sent on its own when the proposal has no plan (`alone`).

export function useAnswer(
  project: string,
  taskKey: string,
  runId: string,
  proposal: Proposal | undefined,
  answersAlone: boolean,
  editable: boolean,
  keep: KeptAnswer,
) {
  const request = useTaskAnswer(project, taskKey);
  const alone = answersAlone ? (proposal?.answer ?? undefined) : undefined;
  const stored = useStoredAnswer<TaskAnswer>({
    runId,
    proposal,
    answer: proposal?.answer ?? undefined,
    alone: answersAlone,
    editable,
    max: LIMITS.ReleaseIn.instructions,
    withAnswer: (whole, answer) => ({ ...whole, answer }),
    keep,
  });
  return {
    ...stored,
    request,
    alone,
    /** Send the answer alone, with the instructions as edited: its click, and Try again. */
    send: () => {
      if (alone) request.send({ ...alone, instructions: stored.instructions });
    },
  };
}

/** The answer's request: Done and Reschedule release the task, Drop drops it; one of them at a time. */
export function useTaskAnswer(project: string, taskKey: string) {
  const release = useReleaseTask(project);
  const drop = useDropTask(project);
  const [action, setAction] = useState<AnswerAction>();
  const [at, setAt] = useState(0);
  const active = action === "drop" ? drop : release;
  const send = (answer: TaskAnswer) => {
    setAction(answer.action);
    setAt(Date.now());
    if (answer.action === "drop") drop.mutate({ key: taskKey, note: "", chat: true });
    else release.mutate({ key: taskKey, instructions: answer.instructions.trim() });
  };
  return {
    send,
    action,
    at,
    isIdle: action === undefined,
    isPending: active.isPending,
    isSuccess: active.isSuccess,
    error: action === undefined ? null : active.error,
  };
}

export type TaskAnswerRequest = ReturnType<typeof useTaskAnswer>;
