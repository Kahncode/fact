import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { runChoicesQuery } from "@/api/chat-choice-queries";
import {
  conversationQuery,
  sessionQuery,
  useCancelQueued,
  usePause,
  useSendMessage,
} from "@/api/planning-queries";
import { runQuery } from "@/api/run-queries";
import type { SentMessage } from "@/components/plan/conversation";
import {
  openQuestions,
  sameAnswers,
  type ChatQuestion,
  type QuestionAnswer,
} from "@/lib/chat-questions";

// What a session page holds of its run, whatever its variant (planning, AI edit): the run, its interactive step's live
// state, the conversation, the composer's text and model pick, and Send (a message shown at once, pending, until the conversation or
// the session's queue holds it; a refused one is taken back into the composer, its reason shown), Cancel of a queued
// message and Pause. The variant adds its panel and its commit.

const NO_QUESTIONS: readonly ChatQuestion[] = [];

interface Pending extends SentMessage {
  /** How many messages the conversation held when it was sent: it lands among the ones after. */
  after: number;
}

/**
 * The session of run `runId` (none before the first run). `status` is the run's status as the page already knows it,
 * until the run itself is read. `withChoices`: the chat may offer choices of model (planning's; AI edit and a gate's
 * chat offer none).
 */
export function useSession(
  runId: string | undefined,
  status: string | undefined,
  withChoices = false,
) {
  const id = runId ?? "";
  const run = useQuery({ ...runQuery(id), enabled: runId !== undefined });
  const going = runId !== undefined && (run.data?.status ?? status) !== "finished";
  const session = useQuery(sessionQuery(id, going));
  const live = going ? session.data : undefined;
  const conversation = useQuery({ ...conversationQuery(id), enabled: runId !== undefined });
  const send = useSendMessage(id);
  // the model picker's: the chat's choices, and the person's pick, which goes with each message from the next on
  const choices = useQuery({ ...runChoicesQuery(id), enabled: going && withChoices });
  const [picked, setPicked] = useState<string>();
  const cancel = useCancelQueued(id);
  const pause = usePause(id);
  const [composing, setComposing] = useState("");
  const [sentAt, setSentAt] = useState(0);
  const [pending, setPending] = useState<Pending | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const waiting = live?.state === "waiting";
  const messages = conversation.data ?? [];
  // the message sent shows pending until the conversation records it or the session holds it queued
  const isPending = (text: string, answers: Schemas["QuestionAnswer"][] | undefined) =>
    pending !== null &&
    (pending.answers.length > 0
      ? sameAnswers(answers, pending.answers) // their text is the API's
      : text === pending.text);
  const landed =
    pending !== null &&
    ((live?.queued != null && isPending(live.queued.text, live.queued.answers)) ||
      messages
        .slice(pending.after)
        .some((m) => m.author_type === "person" && isPending(m.body, m.answers)));
  // once landed it is the queue's or the conversation's to show: dropped, it never comes back as sending when the queued
  // message is cancelled, or in the moment the workflow moves it from the queue into the next turn
  if (landed) setPending(null);
  // a message clears what the last turn said (the plan complete, the check passed, what it asked): until the session is
  // read again, the last read is stale
  const stale = session.dataUpdatedAt < sentAt || send.isPending;
  /** Send a message, or the answers to what the agent asked, whose words the card keeps (`useQuestions`). */
  const sendMessage = (text: string, answers: QuestionAnswer[]) => {
    setSentAt(Date.now()); // before the request: the session read after it answers is fresh again
    setPending({ text, answers, after: messages.length }); // in the conversation at once
    setComposing("");
    send.mutate(
      { text, answers, choice: picked },
      {
        onError: () => {
          setPending(null); // refused: out of the conversation, back in the composer, its reason shown
          if (answers.length === 0) setComposing(text);
          void session.refetch(); // what it asked is open still: the session read again says so
        },
      },
    );
  };
  return {
    runId: id,
    run: run.data,
    going,
    live,
    waiting,
    /** A message is taken now: the session waits for one, or a turn runs (it is queued behind it). */
    canSend: waiting || live?.state === "thinking",
    messages,
    pending: pending && !landed ? pending : undefined,
    /** The last message sent replaced the one queued before it. */
    replaced: send.data?.replaced === true && live?.queued !== null && live?.queued !== undefined,
    send,
    cancel,
    pause,
    composing,
    setComposing,
    choices: going && withChoices ? choices.data : undefined,
    picked,
    setPicked,
    field,
    stale,
    /** What the agent asks and nobody answered yet: the session's, else what an ended one's conversation left open. */
    asked: live ? (live.questions ?? NO_QUESTIONS) : going ? NO_QUESTIONS : openQuestions(messages),
    /** The conversation is being read: what an ended session's agent asked may not be in `asked` yet. */
    reading: conversation.isFetching,
    actionError: send.error ?? cancel.error ?? pause.error,
    /** Add `text` to the composer (a picked answer, a question about a card) and focus it. */
    append: (text: string) => {
      setComposing(composing.trim() ? `${composing.trimEnd()}\n${text}` : text);
      field.current?.focus();
    },
    /** Cancel the queued message: the one sent, whether or not the session was read since, no longer shows. */
    onCancel: () => {
      cancel.mutate(undefined, {
        onSuccess: () => {
          setPending(null);
        },
      });
    },
    onSend: (text: string) => {
      sendMessage(text, []);
    },
    onAnswer: (answers: QuestionAnswer[]) => {
      sendMessage("", answers);
    },
  };
}

export type SessionModel = ReturnType<typeof useSession>;
