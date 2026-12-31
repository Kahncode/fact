import { useEffect, useEffectEvent, useState } from "react";

import { useEditProposal } from "@/api/planning-queries";
import { overLimit } from "@/lib/limits";
import type { Proposal } from "@/lib/proposal";

// The instructions of an answer the agent proposes, as the person edits them (docs/spec/ui-chats.md, An answer): the
// agent's until the person edits them, then theirs, also once the agent proposes another version, until they take the
// agent's (`useAgent`). Alone, with no plan, the person sends them; with a plan, the edit is stored in the proposal, so
// Commit plan gives it, once the field loses focus, and again over an answer the agent proposes after it: the commit
// waits (`commitWhy`) while the proposal does not hold what the panel shows. A task's answer and a gate's alike.

/** The person's version and the agent's latest, for a page whose session is replaced by another run (`keep`). */
export interface AnswerDraft {
  edited?: string | undefined;
  agent?: string | undefined;
}

/** Where a chat's page keeps a draft: above its session, which a new run replaces. */
export interface KeptAnswer {
  draft: AnswerDraft;
  onChange: (draft: AnswerDraft) => void;
}

interface Stored<A> {
  runId: string;
  proposal: Proposal | undefined;
  /** The proposal's answer. */
  answer: A | undefined;
  /** It has no plan to go with: nothing is stored, the person sends it. */
  alone: boolean;
  /** The session takes an edit of its proposal now. */
  editable: boolean;
  /** The API's longest instructions. */
  max: number;
  /** The proposal with another answer. */
  withAnswer: (proposal: Proposal, answer: A) => Proposal;
  keep: KeptAnswer;
}

export function useStoredAnswer<A extends { instructions: string }>({
  runId,
  proposal,
  answer,
  alone,
  editable,
  max,
  withAnswer,
  keep,
}: Stored<A>) {
  const edit = useEditProposal(runId);
  const [edited, setEdited] = useState(keep.draft.edited);
  const [sent, setSent] = useState<string>(); // the edited instructions on their way to the proposal
  const [seen, setSeen] = useState<A>();
  const [agent, setAgent] = useState(keep.draft.agent); // the agent's latest version
  const [replaced, setReplaced] = useState(false); // its answer replaced the person's stored edit
  if (answer && JSON.stringify(answer) !== JSON.stringify(seen)) {
    setSeen(answer);
    // another answer than the one the person's edit stored is the agent's
    // or the person's own, which a new run's proposal holds as stored
    const agents = answer.instructions !== sent && answer.instructions !== edited;
    const kept = agents && edited !== undefined && edited !== agent;
    if (agents) setAgent(answer.instructions);
    if (agents && !kept) setEdited(undefined);
    setReplaced(kept);
    setSent(kept && !alone ? edited : undefined); // a kept edit is stored again
  }
  const instructions = edited ?? answer?.instructions ?? "";
  const tooLong = overLimit(instructions, max);
  const unstored = !alone && answer !== undefined && instructions !== answer.instructions;
  const storing = !alone && edit.isPending;
  const storeError = storing ? null : edit.error;
  const write = (next: A) => {
    if (!proposal) return;
    edit.mutate(withAnswer(proposal, next), {
      onError: () => {
        setSent(undefined);
      },
    });
  };
  const save = (next: A) => {
    setSent(next.instructions);
    setReplaced(false);
    write(next);
  };
  // the agent's answer replaced the person's stored edit: once per such answer, when the proposal takes an edit
  const restore =
    replaced && editable && !alone && !tooLong && answer !== undefined && unstored
      ? JSON.stringify(answer)
      : undefined;
  const keepDraft = useEffectEvent(() => {
    keep.onChange({ edited, agent });
  });
  useEffect(() => {
    keepDraft();
  }, [edited, agent]);
  const storeAgain = useEffectEvent(() => {
    if (answer) write({ ...answer, instructions });
  });
  useEffect(() => {
    if (restore !== undefined) storeAgain();
  }, [restore]);
  return {
    instructions,
    /** The person's version differs from the agent's. */
    edited: edited !== undefined && agent !== undefined && edited !== agent,
    setInstructions: (text: string) => {
      if (edit.isError) edit.reset(); // its reason was about the text before
      setEdited(text);
    },
    /** Take the agent's version back, stored in the plan it goes with. */
    useAgent: () => {
      if (agent === undefined) return;
      setEdited(agent);
      if (!alone && answer && (sent ?? answer.instructions) !== agent) {
        save({ ...answer, instructions: agent });
      }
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
  };
}

export type StoredAnswer = ReturnType<typeof useStoredAnswer<{ instructions: string }>>;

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
