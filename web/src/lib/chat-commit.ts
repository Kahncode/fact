import type { Schemas } from "@/api/client";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import type { IconName } from "@/lib/icons";
import { holdsPlan, type OpenChat } from "@/lib/open-chat";
import { commitLabel } from "@/lib/proposal";
import type { Action, ActionOutcome } from "@/lib/session-action";

// A chat's commit (docs/spec/ui-chats.md, What the commit button says; Actions in the conversation): what its button
// says and why it is off, from what the chat holds, and the words of an action's row. One set of words for every chat.

type Session = Schemas["SessionStatus"];

/** What an action's row says it is, by how it stands. */
export type ActionWords = Record<ActionOutcome, string>;

const PLAN_WORDS: ActionWords = {
  running: "Committing the plan",
  failed: "The plan was not committed",
  done: "Plan committed",
};
const PR_WORDS: ActionWords = {
  running: "Opening the PR",
  failed: "The PR was not opened",
  done: "PR opened",
};
export const ANSWER_WORDS: ActionWords = {
  running: "Sending the answer",
  failed: "The answer was not sent",
  done: "Answered",
};

/** The label of an action that only opens the PR, and a plan's step that does (`fact.sdk.planning`). */
const OPEN_PR = "Open PR";
const FACT_PR_STEP = "fact_pr";

/** Whether the action opens the PR and nothing else. */
export function onlyOpensPr(action: Action): boolean {
  return action.label === OPEN_PR;
}

/** The words of an action's row: a plan written whose PR alone failed says so, not that the plan was not committed. */
export function wordsOf(action: Action): ActionWords {
  const prFailed = action.steps?.some(
    (step) => step.step_id === FACT_PR_STEP && step.state === "failed",
  );
  return onlyOpensPr(action) || prFailed ? PR_WORDS : PLAN_WORDS;
}

export interface ChatCommit {
  /** What it writes: Commit 3 tasks, Commit spec + PR, Open PR. */
  label: string;
  icon: IconName;
  /** It opens a PR beside what it writes: on a phone the label has no icon. */
  withPr: boolean;
  /** It opens a PR and writes nothing else. */
  prAlone: boolean;
  /** Why it is off; undefined when the person may commit. */
  why: string | undefined;
  words: ActionWords;
}

/** Until the agent says its plan is complete. */
const NOT_COMPLETE = "The agent has not finished its plan";
const NO_CHANGE = "No change to .fact/ yet";
/** While the last turn's changes are saved, in the background. */
const SAVING = "Saving the last turn's changes: this waits until they are saved";

function whyOff(
  chat: OpenChat,
  prAlone: boolean,
  live: Session | undefined,
  stale: boolean,
): string | undefined {
  const nothing = prAlone && chat.fact.length === 0 ? NO_CHANGE : NOT_COMPLETE;
  if (!live) return nothing;
  if (live.state === "committing")
    return prAlone ? "The PR is being opened" : "The plan is being committed";
  if (live.state !== "waiting" || stale) return "The agent is working: wait for its answer";
  if (chat.asks) return ANSWER_FIRST;
  if (live.commit_error != null)
    return `${prAlone ? "The PR was not opened" : "The commit failed"}: Try again, or ask the agent for a change`;
  if (live.saving) return SAVING;
  if (live.can_commit) return undefined;
  if (chat.fact.length > 0 && live.check_passed !== true)
    return ".fact/ does not pass its checks yet";
  return prAlone && chat.fact.length > 0
    ? "The agent has written no PR title and summary yet"
    : nothing;
}

/**
 * The chat's commit, from what it holds; none when there is nothing to commit and it is to end in an answer. `live`: its
 * session while its run goes. `stale`: a message was sent since it was read.
 */
export function commitOf(
  chat: OpenChat,
  taskKey: string,
  live: Session | undefined,
  stale: boolean,
): ChatCommit | undefined {
  const planned = holdsPlan(chat);
  const changes = chat.fact.length > 0;
  if (!planned && !changes && (chat.answer || chat.ends === "answer")) return undefined;
  const prAlone = !planned && (changes || chat.ends === "fact_pr");
  const withPr = planned && changes;
  const writes = commitLabel(chat.proposal, taskKey, chat.spec.length);
  return {
    label: prAlone ? OPEN_PR : withPr ? `${writes} + PR` : writes,
    icon: prAlone ? "pr" : "done",
    withPr,
    prAlone,
    why: whyOff(chat, prAlone, live, stale),
    words: prAlone ? PR_WORDS : PLAN_WORDS,
  };
}
