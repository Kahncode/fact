import type { Schemas } from "@/api/client";
import { isEditKey } from "@/lib/chats";
import { resultsOfChatKey } from "@/lib/results-chat";
import type { Status } from "@/lib/status";

// The open chat's state (docs/spec/ui-chats.md, The list), from what its page reads: the rule its row's state follows in
// the API (`fact.api.chat_states`), so the header and the row say the same.

export type ChatState = Schemas["ChatOut"]["state"];

/** Where a chat stands, as its row and its header say it: a state's dot and word (`CHAT_STATES`), or how it ended. */
export interface ChatWord {
  status: Status;
  word: string;
  pulse?: boolean | undefined;
}

/** The states of a chat going on by itself: what a pause takes the place of, and what changes with no hint. */
const WORKING: ReadonlySet<ChatState> = new Set([
  "answering",
  "committing_plan",
  "opening_pr",
  "saving_draft",
]);

/** Whether a chat in `state` goes on by itself, or would if it were not paused. */
export function isGoingOn(state: ChatState): boolean {
  return state === "paused" || WORKING.has(state);
}

export interface ChatReads {
  /** Its last run; none while it is being read. */
  run:
    | Pick<Schemas["RunDetail"], "id" | "task_key" | "status" | "outcome" | "paused" | "prs">
    | undefined;
  /** The run's session: its status, `none` once the run is in no session, `unknown` when that cannot be read, and undefined while it is being read. */
  session:
    | Pick<Schemas["SessionStatus"], "state" | "can_commit" | "commit_error" | "output">
    | "none"
    | "unknown"
    | undefined;
  /** The conversation across the task's runs, oldest first; none while it is being read. */
  messages: readonly Pick<Schemas["MessageOut"], "run_id" | "author_type">[] | undefined;
  /** A message was just sent, which the session read last does not know of. */
  sent: boolean;
}

/** Whether the session's commit opens its `.fact/` PR and writes nothing else: its proposal holds the PR alone. */
function opensPrAlone({ output }: Pick<Schemas["SessionStatus"], "output">): boolean {
  const lists = [output?.create, output?.edit, output?.close];
  const writes = lists.some((list) => Array.isArray(list) && list.length > 0);
  return output?.fact_pr != null && !writes && !output.commit_title;
}

function sessionState(
  session: Exclude<ChatReads["session"], undefined>,
  itsKey: boolean,
): ChatState {
  if (session === "unknown") return "your_turn";
  const ownPr = itsKey || (session !== "none" && opensPrAlone(session));
  if (session === "none" || session.state === "committing")
    return ownPr ? "opening_pr" : "committing_plan";
  if (session.state === "thinking" || session.state === "applying") return "answering";
  if (session.state === "stopping") return "saving_draft";
  if (session.can_commit && session.commit_error == null)
    return ownPr ? "ready_for_pr" : "ready_to_commit";
  return "your_turn";
}

function unpaused({ run, session, messages, sent }: ChatReads): ChatState | undefined {
  if (run?.status !== "finished" && sent) return "answering";
  if (!run) return undefined;
  const ownPr = isEditKey(run.task_key) || resultsOfChatKey(run.task_key) !== undefined;
  if (run.status === "finished") {
    const inReview = ownPr || run.prs?.some((pr) => pr.state === "open");
    return inReview && run.outcome === "succeeded" ? "in_review" : "draft";
  }
  if (!messages) return undefined;
  const last = messages.at(-1);
  if (last?.run_id !== run.id || last.author_type === "person") return "answering";
  return session && sessionState(session, ownPr);
}

/** The state of a chat that has a run; none until what tells it is read. */
export function chatState(reads: ChatReads): ChatState | undefined {
  const state = unpaused(reads);
  return state && reads.run?.paused && WORKING.has(state) ? "paused" : state;
}
