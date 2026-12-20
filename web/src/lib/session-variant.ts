import { createContext, useContext } from "react";

import type { IconName } from "@/lib/icons";

// The session page's variants (docs/spec/ui-chats.md, Planning view; AI edit; Chats): planning a task, AI edit of a
// project's `.fact/`, a new project's setup (docs/spec/onboarding.md), and a gate's chat, whose answer the person sends to the gate (docs/spec/asking-a-person.md). One page, every component shared: the variant decides only the panel, the main
// action and the words, which every component reads here (`useSessionCopy`) rather than taking them as props.

export type SessionVariant = "planning" | "edit" | "gate" | "setup";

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
  /** The panel's name and its empty state. */
  changes: string;
  noChange: string;
  noChangeWords: string;
  /** What stays after Discard. */
  discardStays: string;
}

export const SESSION_COPY: Record<SessionVariant, SessionCopy> = {
  planning: {
    agent: "Planner",
    composer: "Message the planner",
    commit: "Commit plan",
    commitIcon: "done",
    committing: "Committing the plan",
    commitFailed: "The plan was not committed",
    committed: "Plan committed",
    done: "Committed",
    changes: "Spec changes",
    noChange: "No spec change yet",
    noChangeWords: "Blank pages, for now.",
    discardStays:
      "The conversation and the runs stay, as history. You can start a new session on the task afresh.",
  },
  edit: {
    agent: "Agent",
    composer: "Message the agent",
    commit: "Open PR",
    commitIcon: "pr",
    committing: "Opening the PR",
    commitFailed: "The PR was not opened",
    committed: "PR opened",
    done: "In review",
    changes: ".fact/ changes",
    noChange: "No change yet",
    noChangeWords: "Talk first, edit later.",
    discardStays:
      "The conversation and the runs stay, as history. AI edit starts a new session afresh.",
  },
  setup: {
    agent: "Agent",
    composer: "Message the agent",
    commit: "Open PR",
    commitIcon: "pr",
    committing: "Opening the PR",
    commitFailed: "The PR was not opened",
    committed: "PR opened",
    done: "In review",
    changes: "The files fact writes",
    noChange: "No file yet",
    noChangeWords: "The agent is still reading.",
    discardStays: "The conversation stays, as history.",
  },
  gate: {
    agent: "Agent",
    composer: "Message the agent",
    commit: "Send answer",
    commitIcon: "send",
    committing: "Sending the answer",
    commitFailed: "The answer was not sent",
    committed: "Answered",
    done: "Answered",
    changes: "The gate's answer",
    noChange: "No proposal yet",
    noChangeWords: "Talk first, answer later.",
    discardStays: "The conversation and the runs stay, as history.",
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
