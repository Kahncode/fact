import { useState } from "react";

import { useEditProposal } from "@/api/planning-queries";
import { overLimit } from "@/lib/limits";
import type { Proposal } from "@/lib/proposal";

// The instructions of an answer the agent proposes, as the person edits them (docs/spec/planning-sessions.md, An
// answer): the agent's until then, and again once it proposes another answer. Alone, with no plan, the person sends
// them; with a plan, the edit is stored in the proposal, so Commit plan gives it, once the field loses focus: the
// commit waits (`commitWhy`) while the proposal does not hold what the panel shows. A task's answer and a gate's alike.

interface Stored<A> {
  runId: string;
  proposal: Proposal | undefined;
  /** The proposal's answer. */
  answer: A | undefined;
  /** It has no plan to go with: nothing is stored, the person sends it. */
  alone: boolean;
  /** The API's longest instructions. */
  max: number;
  /** The proposal with another answer. */
  withAnswer: (proposal: Proposal, answer: A) => Proposal;
}

export function useStoredAnswer<A extends { instructions: string }>({
  runId,
  proposal,
  answer,
  alone,
  max,
  withAnswer,
}: Stored<A>) {
  const edit = useEditProposal(runId);
  const [edited, setEdited] = useState<string>();
  const [sent, setSent] = useState<string>(); // the edited instructions on their way to the proposal
  const [seen, setSeen] = useState(answer);
  if (answer && JSON.stringify(answer) !== JSON.stringify(seen)) {
    // another answer than the edit was made on: the agent's replaces it; the person's own, now stored, keeps it
    setSeen(answer);
    if (answer.instructions !== sent) setEdited(undefined);
    setSent(undefined);
  }
  const instructions = edited ?? answer?.instructions ?? "";
  const tooLong = overLimit(instructions, max);
  const unstored = !alone && answer !== undefined && instructions !== answer.instructions;
  const storing = !alone && edit.isPending;
  const storeError = storing ? null : edit.error;
  const save = (next: A) => {
    if (!proposal) return;
    setSent(next.instructions);
    edit.mutate(withAnswer(proposal, next), {
      onError: () => {
        setSent(undefined);
      },
    });
  };
  return {
    instructions,
    setInstructions: (text: string) => {
      if (edit.isError) edit.reset(); // its reason was about the text before
      setEdited(text);
    },
    storing,
    /** Why the edited answer that goes with the plan could not be stored. */
    storeError,
    /** Why the plan cannot be committed for its answer's instructions; undefined when it holds what the panel shows. */
    commitWhy: commitWhy({ unstored, storing, tooLong, failed: unstored && storeError !== null }),
    /** Store the edited instructions of an answer that goes with the plan; too long, they would be refused. */
    store: () => {
      if (alone || !answer || tooLong) return;
      if (instructions === (sent ?? answer.instructions)) return;
      save({ ...answer, instructions });
    },
    /** Store another answer that goes with the plan at once, with the instructions as edited. */
    change: (next: Omit<A, "instructions">) => {
      if (alone || tooLong) return;
      save({ ...next, instructions } as A);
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
