import { createContext, useContext } from "react";

import type { IconName } from "@/lib/icons";

// The session page's two variants (docs/spec/11-ui-and-notifications.md, Planning view; AI edit): planning a task, and
// AI edit of a project's `.fact/`. One page, every component shared: the variant decides only the panel, the main
// action and the words, which every component reads here (`useSessionCopy`) rather than taking them as props.

export type SessionVariant = "planning" | "edit";

export interface SessionCopy {
  /** Who answers in the conversation. */
  agent: string;
  /** The header's first fact. */
  session: string;
  /** The composer's name. */
  composer: string;
  /** The main action (the session's commit), and its icon. */
  commit: string;
  commitIcon: IconName;
  /** While the commit runs: the conversation's note and the header's chip. */
  committing: string;
  /** The header's chip once the commit ended the run. */
  committed: string;
  /** The panel's name, its empty state and the line under its changes. */
  changes: string;
  noChange: string;
  noChangeWords: string;
  notPushed: string;
  landed: string;
  /** What stays after Discard. */
  discardStays: string;
}

export const SESSION_COPY: Record<SessionVariant, SessionCopy> = {
  planning: {
    agent: "Planner",
    session: "Planning session",
    composer: "Message the planner",
    commit: "Commit plan",
    commitIcon: "done",
    committing: "Committing the plan",
    committed: "Committed",
    changes: "Spec changes",
    noChange: "No spec change yet",
    noChangeWords: "Blank pages, for now.",
    notPushed: "Nothing is pushed until you commit the plan.",
    landed: "Landed on the default branch with the commit.",
    discardStays:
      "The conversation and the runs stay, as history. Plan on the task starts a new session afresh.",
  },
  edit: {
    agent: "Agent",
    session: "AI edit",
    composer: "Message the agent",
    commit: "Open PR",
    commitIcon: "pr",
    committing: "Opening the PR",
    committed: "PR opened",
    changes: ".fact/ changes",
    noChange: "No change yet",
    noChangeWords: "The agent changes .fact/ once you agree on what to change.",
    notPushed: "Nothing reaches the default branch: Open PR opens a PR you review and merge.",
    landed: "In the PR, for you to review and merge on GitHub.",
    discardStays:
      "The conversation and the runs stay, as history. AI edit starts a new session afresh.",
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
