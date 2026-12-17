import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { runChoicesQuery } from "@/api/chat-choice-queries";
import {
  conversationQuery,
  sessionQuery,
  useCancelQueued,
  usePause,
  useSendMessage,
} from "@/api/planning-queries";
import { runQuery } from "@/api/run-queries";

// What a session page holds of its run, whatever its variant (planning, AI edit): the run, its interactive step's live
// state, the conversation, the composer's text and model pick, and Send (a message shown at once, pending, until the conversation or
// the session's queue holds it; a refused one is taken back into the composer, its reason shown), Cancel of a queued
// message and Pause. The variant adds its panel and its commit.

interface Pending {
  text: string;
  /** How many messages the conversation held when it was sent: it lands among the ones after. */
  after: number;
}

/**
 * The session of run `runId` (none before the first run). `status` is the run's status as the page already knows it,
 * until the run itself is read. `poll`: while the run goes, read it and its conversation every `poll` ms, for a run
 * whose hints the page's stream does not carry (an AI edit's is the factory's). `withChoices`: the chat may offer
 * choices of model (planning's; AI edit and a gate's chat run in the factory project, which offers none).
 */
export function useSession(
  runId: string | undefined,
  status: string | undefined,
  poll?: number,
  withChoices = false,
) {
  const id = runId ?? "";
  const run = useQuery({
    ...runQuery(id),
    enabled: runId !== undefined,
    refetchInterval: (query) => (poll && query.state.data?.status !== "finished" ? poll : false),
  });
  const going = runId !== undefined && (run.data?.status ?? status) !== "finished";
  const session = useQuery(sessionQuery(id, going));
  const live = going ? session.data : undefined;
  const busy = live !== undefined && live.state !== "waiting";
  const conversation = useQuery({
    ...conversationQuery(id, busy, going ? poll : undefined),
    enabled: runId !== undefined,
  });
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
  const landed =
    pending !== null &&
    (live?.queued?.text === pending.text ||
      messages
        .slice(pending.after)
        .some((m) => m.author_type === "person" && m.body === pending.text));
  // once landed it is the queue's or the conversation's to show: dropped, it never comes back as sending when the queued
  // message is cancelled, or in the moment the workflow moves it from the queue into the next turn
  if (landed) setPending(null);
  return {
    runId: id,
    run: run.data,
    going,
    live,
    waiting,
    /** A message is taken now: the session waits for one, or a turn runs (it is queued behind it). */
    canSend: waiting || live?.state === "thinking",
    messages,
    pending: pending && !landed ? pending.text : undefined,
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
    // a message clears what the last turn said (the plan complete, the check passed): until the session is read again,
    // the last read is stale
    stale: session.dataUpdatedAt < sentAt || send.isPending,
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
      setSentAt(Date.now()); // before the request: the session read after it answers is fresh again
      setPending({ text, after: messages.length }); // in the conversation at once
      setComposing("");
      send.mutate(
        { text, choice: picked },
        {
          onError: () => {
            setPending(null); // refused: out of the conversation, back in the composer, its reason shown
            setComposing(text);
          },
        },
      );
    },
  };
}

export type SessionModel = ReturnType<typeof useSession>;
