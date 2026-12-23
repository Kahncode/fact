import { useState } from "react";

import { useEditProposal } from "@/api/planning-queries";
import { useDropTask, useReleaseTask } from "@/api/task-queries";
import { answerAlone, type AnswerAction, type Proposal, type TaskAnswer } from "@/lib/proposal";

// The planning chat's answer for its task (docs/spec/planning-sessions.md, An answer): its instructions as the person
// edits them (the planner's until then), the answer sent on its own when the proposal has no plan (`alone`), and,
// with a plan, its edited instructions stored in the proposal once the field loses focus, so Commit plan gives them.

export function useAnswer(
  project: string,
  taskKey: string,
  runId: string,
  proposal: Proposal | undefined,
  specFiles: number,
) {
  const request = useTaskAnswer(project, taskKey);
  const edit = useEditProposal(runId);
  const [edited, setEdited] = useState<string>();
  const answer = proposal?.answer ?? undefined;
  const instructions = edited ?? answer?.instructions ?? "";
  const alone = answerAlone(proposal, specFiles);
  return {
    request,
    alone,
    instructions,
    setInstructions: setEdited,
    /** Send the answer alone, with the instructions as edited: its click, and Try again. */
    send: () => {
      if (alone) request.send({ ...alone, instructions });
    },
    /** Store the edited instructions of an answer that goes with the plan. */
    store: () => {
      if (alone || !proposal || !answer || edited === undefined || edited === answer.instructions)
        return;
      edit.mutate({ ...proposal, answer: { ...answer, instructions: edited } });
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
