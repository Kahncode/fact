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
import { Refusal } from "@/api/refusal";
import { isSaid, type StartedChat } from "@/api/started-chats";
import type { SentMessage } from "@/components/plan/conversation";
import { useAttachments } from "@/components/plan/use-attachments";
import { useComposing } from "@/components/plan/use-composing";
import {
  openQuestions,
  sameAnswers,
  type ChatQuestion,
  type QuestionAnswer,
} from "@/lib/chat-questions";
import { chatState } from "@/lib/chat-state";

// What a session page holds of its run, whatever its variant (planning, AI edit): the run, its interactive step's live
// state, the conversation, the composer's text and model pick, and Send (a message shown at once, pending, until the conversation or
// the session's queue holds it; a refused one is taken back into the composer, its reason shown), Cancel of a queued
// message and Pause. The variant adds its panel and its commit.

type Message = Schemas["MessageOut"];

const NO_QUESTIONS: readonly ChatQuestion[] = [];
/** The status of `GET /runs/{id}/session` when the run is in no interactive step. */
const IN_NO_SESSION = 409;

interface Pending extends SentMessage {
  /** How many messages the conversation held when it was sent: it lands among the ones after. */
  after: number;
}

/**
 * The session, in `project`, of run `runId` (none before the first run). `status` is the run's status as the page already knows it,
 * until the run itself is read. `withChoices`: the chat may offer choices of model (planning's; AI edit and a gate's
 * chat offer none). `started`: the first message that just started the run, shown until the conversation records it.
 * `handed`: what a button asked, nothing sent: its composer takes it.
 */
export function useSession(
  project: string,
  runId: string | undefined,
  status: string | undefined,
  withChoices = false,
  started?: StartedChat,
  handed?: string,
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
  const [composing, setComposing] = useComposing(handed);
  const attached = useAttachments(project);
  const [sentAt, setSentAt] = useState(0);
  const [pending, setPending] = useState<readonly Pending[]>(() =>
    // a task's body opens the conversation by itself, unless it came with files, which only the message has
    isSaid(started) && started.runId === runId && (!started.isTaskBody || started.files.length > 0)
      ? [{ text: started.message, answers: [], files: started.files, after: 0, taken: true }]
      : [],
  );
  const field = useRef<HTMLTextAreaElement>(null);
  const waiting = live?.state === "waiting";
  const messages = conversation.data ?? [];
  // the chat was just started: until the agent's first reply, what the person writes joins its first turn
  const starting =
    going &&
    (live === undefined || live.joins_turn) &&
    conversation.isSuccess &&
    !messages.some((m) => m.author_type === "agent" && m.run_id === id);
  // a message sent shows pending until the conversation records it or the session holds it queued
  const hasLanded = (sent: Pending) => {
    const isIt = (text: string, { answers, files }: Pick<Partial<Message>, "answers" | "files">) =>
      sent.files.length > 0
        ? sent.files.every(({ id }) => files?.some((file) => file.id === id)) // sent once: they tell alone
        : sent.answers.length > 0
          ? sameAnswers(answers, sent.answers) // their text is the API's
          : text.trim() === sent.text.trim();
    return (
      (live?.queued != null && isIt(live.queued.text, live.queued)) ||
      messages
        .slice(sent.after)
        .some((m) => m.author_type === "person" && m.run_id === id && isIt(m.body, m))
    );
  };
  const waited = pending.filter((sent) => !hasLanded(sent));
  // once landed it is the queue's or the conversation's to show: dropped, it never comes back as sending when the queued
  // message is cancelled, or in the moment the workflow moves it from the queue into the next turn
  if (waited.length < pending.length) setPending(waited);
  // a message clears what the last turn said (the plan complete, the check passed, what it asked): until the session is
  // read again, the last read is stale
  const stale = session.dataUpdatedAt < sentAt || send.isPending;
  // a run in no session any more answers 409, whatever was read before
  const inNoSession = session.error instanceof Refusal && session.error.status === IN_NO_SESSION;
  const state = chatState({
    run: run.data,
    session: inNoSession ? "none" : (session.data ?? (session.isError ? "unknown" : undefined)),
    messages: conversation.data,
    sent: stale || waited.length > 0,
  });
  /** Send a message, or the answers to what the agent asked, whose words the card keeps (`useQuestions`). */
  const sendMessage = (text: string, answers: QuestionAnswer[]) => {
    setSentAt(Date.now()); // before the request: the session read after it answers is fresh again
    const files = attached.take();
    const sent: Pending = { text, answers, files, after: messages.length };
    // in the conversation at once; one queued behind a turn is replaced, one that joins the first turn is not
    setPending((before) => (starting ? [...before, sent] : [sent]));
    setComposing("");
    send.mutate(
      { text, answers, files, choice: picked },
      {
        onSuccess: ({ queued }) => {
          if (!starting) return;
          // a draft being restored queues it after all, one at most
          setPending((before) =>
            queued
              ? before.filter((each) => each === sent)
              : before.map((each) => (each === sent ? { ...sent, taken: true } : each)),
          );
        },
        onError: () => {
          setPending((before) => before.filter((each) => each !== sent)); // refused: out of the conversation, back in the composer, its reason shown
          if (answers.length === 0) setComposing(text);
          attached.putBack(files);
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
    canSend: waiting || live?.state === "thinking" || starting,
    /** The chat was started and its agent has not replied yet: a message joins its first turn. */
    starting,
    /** Where the chat stands, as its header and its row say it; none before it starts, and until it is read. */
    state,
    messages,
    pending: waited,
    /** The last message sent replaced the one queued before it. */
    replaced: send.data?.replaced === true && live?.queued !== null && live?.queued !== undefined,
    send,
    cancel,
    pause,
    composing,
    setComposing,
    attached,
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
          setPending([]);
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
