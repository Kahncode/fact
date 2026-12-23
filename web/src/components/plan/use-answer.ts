import { useState } from "react";

import { LIMITS } from "@/api/limits";
import { useEditProposal } from "@/api/planning-queries";
import { useDropTask, useReleaseTask } from "@/api/task-queries";
import { overLimit } from "@/lib/limits";
import { answerAlone, type AnswerAction, type Proposal, type TaskAnswer } from "@/lib/proposal";

// The planning chat's answer for its task (docs/spec/planning-sessions.md, An answer): its instructions as the person
// edits them (the planner's until then, and again once it proposes another answer), the answer sent on its own when the
// proposal has no plan (`alone`), and, with a plan, its edited instructions stored in the proposal once the field loses
// focus, so Commit plan gives them: it waits (`commitWhy`) while the proposal does not hold what the panel shows.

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
  const [sent, setSent] = useState<string>(); // the edited instructions on their way to the proposal
  const answer = proposal?.answer ?? undefined;
  const [seen, setSeen] = useState(answer);
  if (answer && (answer.action !== seen?.action || answer.instructions !== seen.instructions)) {
    // another answer than the edit was made on: the planner's replaces it; the person's own, now stored, keeps it
    setSeen(answer);
    if (answer.instructions !== sent) setEdited(undefined);
    setSent(undefined);
  }
  const instructions = edited ?? answer?.instructions ?? "";
  const alone = answerAlone(proposal, specFiles);
  const tooLong = overLimit(instructions, LIMITS.ReleaseIn.instructions);
  const unstored = !alone && answer !== undefined && instructions !== answer.instructions;
  const storing = !alone && edit.isPending;
  const storeError = unstored && !storing ? edit.error : null;
  return {
    request,
    alone,
    instructions,
    setInstructions: setEdited,
    storing,
    /** Why the edited instructions of an answer that goes with the plan could not be stored. */
    storeError,
    /** Why the plan cannot be committed for its answer's instructions; undefined when it holds what the panel shows. */
    commitWhy: commitWhy({ unstored, storing, tooLong, failed: storeError !== null }),
    /** Send the answer alone, with the instructions as edited: its click, and Try again. */
    send: () => {
      if (alone) request.send({ ...alone, instructions });
    },
    /** Store the edited instructions of an answer that goes with the plan; too long, they would be refused. */
    store: () => {
      if (alone || !proposal || !answer || tooLong) return;
      if (instructions === (sent ?? answer.instructions)) return;
      setSent(instructions);
      edit.mutate(
        { ...proposal, answer: { ...answer, instructions } },
        {
          onError: () => {
            setSent(undefined);
          },
        },
      );
    },
  };
}

function commitWhy(answer: {
  unstored: boolean;
  storing: boolean;
  tooLong: boolean;
  failed: boolean;
}): string | undefined {
  if (answer.unstored && answer.tooLong) return "The instructions are too long";
  if (answer.failed) return "The edited instructions could not be stored: edit them again";
  if (answer.unstored || answer.storing) return "The edited instructions are not stored yet";
  return undefined;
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
