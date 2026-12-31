import type { ReactNode } from "react";

import type { SentFile } from "@/api/chat-uploads";
import type { Schemas } from "@/api/client";
import type { PrepareTarget } from "@/api/prepare-queries";
import type { StartedChat } from "@/api/started-chats";
import type { OpeningMessage, TimedRow } from "@/components/plan/conversation";
import type { DiscardAction } from "@/components/plan/session-actions";
import type { QuestionAnswer } from "@/lib/chat-questions";
import type { ChatAbout, ChatEnds, ChatPr } from "@/lib/open-chat";

// What the one page of a chat (`ChatPage`) is given of the chat it opens: what it is about, its run, and the API calls
// its actions make, which differ by workflow. How the page looks never depends on them: it follows what the chat holds.

type Run = Schemas["RunDetail"];
type Message = Schemas["MessageOut"];

/** A message sent to a chat with no run going. */
export interface Restart {
  text: string;
  answers: QuestionAnswer[];
  files: readonly SentFile[];
  choice: string | undefined;
}

/**
 * Where a chat whose run ended stands: a draft its next message resumes, its PR in review, committed (a message starts
 * a new chat from it), or to start afresh (never started, or discarded). None: it takes no message any more.
 */
export type Rest = "draft" | "in_review" | "committed" | "afresh";

export interface Restarting {
  /** Send it; `onRefused` once the API refused it. */
  send: (message: Restart, onRefused: () => void) => void;
  isPending: boolean;
  error: Error | null;
  /** The API's longest message here (`LIMITS`). */
  max: number;
  /** What to prepare at the first keystroke, by where the chat stands (none before its first message). */
  prepares: (rest: Rest | undefined) => PrepareTarget | undefined;
  /** Its default message, in the field of a chat to start afresh. */
  first: string;
}

export interface ChatSource {
  /** The project its run is in. */
  project: string;
  about: ChatAbout;
  /** The task its plan is about, whose fate the commit says; "" before the chat has one. */
  taskKey: string;
  title: string;
  /** What it was opened on, over a page (`AboutRow`). */
  aboutRow?: ReactNode;
  crumbs: ReactNode;
  /** The conversation's first row: why the task is held, what the run asks. */
  lead?: ReactNode;
  /** The first message, when it is its task's body. */
  opening?: OpeningMessage | undefined;
  /** What the conversation says before any message. */
  empty?: ReactNode;
  runId: string | undefined;
  runStatus: string | undefined;
  /** The first message that just started its run. */
  started?: StartedChat | undefined;
  /** What a button asked of a chat already going: in its field, for the person to send; `onSent` once they did. */
  handed?: string | undefined;
  onSent?: () => void;
  /** What its workflow's step offers in the composer: a choice of model, the repository's commands. */
  offers: boolean;
  /** What it is to end in while it holds nothing (`ChatEnds`), by its session while its run goes. */
  ends: (live: Schemas["SessionStatus"] | undefined) => ChatEnds;
  /** Why this person may not commit it. */
  refused?: string | undefined;
  /** Its PR, when another run than its last may have opened it. */
  pr?: ChatPr | undefined;
  /** Deletes what the session keeps; `needsPlan`: only once it holds a plan is there anything to delete. */
  discard: DiscardAction & { needsPlan?: boolean };
  /** Where it stands once `run` ended. */
  rest: (run: Run) => Rest | undefined;
  restart: Restarting;
  /** Rows of its own among the messages: the ending taken in a chat on results. */
  rows?: (messages: readonly Message[]) => { messages: Message[]; rows: TimedRow[] };
  /** The agent ended another turn: what the page reads elsewhere of its proposal is read again. */
  onTurn?: () => unknown;
}
