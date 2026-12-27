import { createContext, useContext } from "react";

import type { IconName } from "@/lib/icons";

// The session page's variants (docs/spec/ui-chats.md, Planning view; AI edit; Chats): planning a task, AI edit of a
// project's `.fact/`, and a gate's chat, whose answer the person sends to the gate (docs/spec/asking-a-person.md), or
// whose plan they commit as planning's once it has one (`gate_plan`); and a chat on results (docs/spec/experiments.md),
// which ends in an answer or, once the person took one that changes `.fact/`, goes on as AI edit's (`results_change`). One page, every component shared: the variant
// decides only the panel, the main action and the words, which every component reads here (`useSessionCopy`) rather than
// taking them as props.

export type SessionVariant =
  "planning" | "edit" | "gate" | "gate_plan" | "results" | "results_change";

export interface SessionCopy {
  /** Who answers in the conversation. */
  agent: string;
  /** The composer's name. */
  composer: string;
  /** The main action (the session's commit), and its icon. */
  commit: string;
  commitIcon: IconName;
  /** The commit's row in the conversation (docs/spec/ui-chats.md, Actions in the conversation): running, failed,
   * done; the header's chip says the first and the last too. */
  committing: string;
  commitFailed: string;
  committed: string;
  /** The header's chip once the commit ended the run. */
  done: string;
  /** The panel's name beside Chat, on a narrow window. */
  panel: string;
  /** What the panel holds, and its empty state. */
  changes: string;
  noChange: string;
  noChangeWords: string;
  /** What stays after Discard. */
  discardStays: string;
}

/** What Commit plan says, in a planning chat and in a gate's. */
const COMMIT_PLAN = {
  commit: "Commit plan",
  commitIcon: "done",
  committing: "Committing the plan",
  commitFailed: "The plan was not committed",
  committed: "Plan committed",
  done: "Committed",
  panel: "Plan",
  changes: "Spec changes",
  noChange: "No spec change yet",
  noChangeWords: "Blank pages, for now.",
} as const;

/** What Open PR says, in AI edit and in a chat on results that changes `.fact/`. */
const OPEN_PR = {
  commit: "Open PR",
  commitIcon: "pr",
  committing: "Opening the PR",
  commitFailed: "The PR was not opened",
  committed: "PR opened",
  done: "In review",
  panel: "Changes",
  changes: ".fact/ changes",
  noChange: "No change yet",
  noChangeWords: "Talk first, edit later.",
} as const;

export const SESSION_COPY: Record<SessionVariant, SessionCopy> = {
  planning: {
    agent: "Planner",
    composer: "Message the planner",
    ...COMMIT_PLAN,
    discardStays:
      "The conversation and the runs stay, as history. You can start a new session on the task afresh.",
  },
  edit: {
    agent: "Agent",
    composer: "Message the agent",
    ...OPEN_PR,
    discardStays:
      "The conversation and the runs stay, as history. AI edit starts a new session afresh.",
  },
  gate: {
    agent: "Agent",
    composer: "Message the agent",
    commit: "Answer",
    commitIcon: "send",
    committing: "Sending the answer",
    commitFailed: "The answer was not sent",
    committed: "Answered",
    done: "Answered",
    panel: "Answer",
    changes: "The gate's answer",
    noChange: "No proposal yet",
    noChangeWords: "Talk first, answer later.",
    discardStays: "The conversation and the runs stay, as history.",
  },
  gate_plan: {
    agent: "Agent",
    composer: "Message the agent",
    ...COMMIT_PLAN,
    discardStays:
      "The conversation and the runs stay, as history. The gate still waits for its answer.",
  },
  results: {
    agent: "Agent",
    composer: "Message the agent",
    ...OPEN_PR,
    done: "Answered",
    panel: "Answer",
    discardStays: "The conversation, the runs and the results stay.",
  },
  results_change: {
    agent: "Agent",
    composer: "Message the agent",
    ...OPEN_PR,
    discardStays: "The conversation, the runs and the results stay.",
  },
};

/** The variant of the session page the component is on; planning outside one. */
export const SessionVariantContext = createContext<SessionVariant>("planning");

export function useSessionCopy(): SessionCopy {
  return SESSION_COPY[useContext(SessionVariantContext)];
}

export function useSessionVariant(): SessionVariant {
  return useContext(SessionVariantContext);
}
