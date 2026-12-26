import { useState, type ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import { useStartResultsChat, type ResultsChat } from "@/api/results-chat-queries";
import { Composer } from "@/components/plan/composer";
import { DiscardButton } from "@/components/plan/session-actions";
import { ActionError } from "@/components/ui/action-error";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";

// A chat on results once no run of it goes: a draft's composer, whose Send resumes it, beside Discard draft; its open
// PR's, whose Send changes it; nothing once it ended.

export function ResultsEnded({
  chat,
  asked,
  reading,
  after,
  refused = null,
}: {
  chat: ResultsChat;
  /** What the agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
  /** The button that takes the ending proposed. */
  after?: ReactNode;
  /** Why the API refused that button. */
  refused?: Error | null;
}) {
  const start = useStartResultsChat(chat.project);
  const [composing, setComposing] = useState("");
  if (chat.state === "ended") return null;
  const onPr = chat.state === "open_pr";
  const send = (message: string, answers: QuestionAnswer[] = []) => {
    start.mutate({ subject: chat.subject, name: chat.name, message, answers });
  };
  return (
    <Composer
      project={chat.project}
      value={composing}
      max={onPr ? LIMITS.RunStart.instructions : LIMITS.ResultsChatIn.message}
      onChange={setComposing}
      onSend={send}
      asking={
        onPr
          ? undefined
          : {
              questions: asked,
              reading,
              sent: start.isPending || start.isSuccess,
              refused: start.isError,
              onAnswer: (answers) => {
                send("", answers);
              },
            }
      }
      canSend
      sending={start.isPending}
      sendPrimary={!onPr && after === undefined}
      after={after}
      placeholder={onPr ? "Ask for a change to this PR…" : "Message the agent…"}
      error={
        start.error ? (
          <ActionError error={start.error} what="start the session" />
        ) : (
          <ActionError error={refused} />
        )
      }
      discard={
        !onPr && (
          <DiscardButton project={chat.project} taskKey={chat.key ?? ""} label="Discard draft" />
        )
      }
    />
  );
}
