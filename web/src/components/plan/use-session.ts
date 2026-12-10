import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { conversationQuery, sessionQuery, usePause, useSendMessage } from "@/api/planning-queries";
import { runQuery } from "@/api/run-queries";

// What a session page holds of its run, whatever its variant (planning, AI edit): the run, its interactive step's live
// state, the conversation, the composer's text, and Send and Pause. The variant adds its panel and its commit.

/**
 * The session of run `runId` (none before the first run). `status` is the run's status as the page already knows it,
 * until the run itself is read. `poll`: while the run goes, read it and its conversation every `poll` ms, for a run
 * whose hints the page's stream does not carry (an AI edit's is the factory's).
 */
export function useSession(runId: string | undefined, status: string | undefined, poll?: number) {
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
  const pause = usePause(id);
  const [composing, setComposing] = useState("");
  const [sentAt, setSentAt] = useState(0);
  const field = useRef<HTMLTextAreaElement>(null);
  const waiting = live?.state === "waiting";
  return {
    runId: id,
    run: run.data,
    going,
    live,
    waiting,
    messages: conversation.data ?? [],
    send,
    pause,
    composing,
    setComposing,
    field,
    // a message clears what the last turn said (the plan complete, the check passed): until the session is read again,
    // the last read is stale
    stale: session.dataUpdatedAt < sentAt || send.isPending,
    actionError: send.error ?? pause.error,
    /** Add `text` to the composer (a picked answer, a question about a card) and focus it. */
    append: (text: string) => {
      setComposing(composing.trim() ? `${composing.trimEnd()}\n${text}` : text);
      field.current?.focus();
    },
    onSend: (text: string) => {
      setSentAt(Date.now()); // before the request: the session read after it answers is fresh again
      send.mutate(text, {
        onSuccess: () => {
          setComposing("");
        },
      });
    },
  };
}

export type SessionModel = ReturnType<typeof useSession>;
