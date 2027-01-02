import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { runChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { NewChatButton } from "@/components/chats/new-chat";
import type { ChatSource, Rest } from "@/components/plan/chat-source";
import { Composer } from "@/components/plan/composer";
import { DiscardButton } from "@/components/plan/session-actions";
import { useRestart } from "@/components/plan/use-restart";
import { ActionError } from "@/components/ui/action-error";
import type { ChatQuestion } from "@/lib/chat-questions";

// The composer of a chat whose run ended (docs/spec/ui-chats.md, Once the run ended): Send resumes a draft (Discard
// draft and End chat behind `⋯`), starts a session on the branch of a PR in review, or, once committed or ended, a new chat from this one (New
// chat beside it). Discarded, the field holds the default message. Nothing starts without a message.

const PLACEHOLDERS: Record<Rest, string> = {
  draft: "Message the agent…",
  in_review: "Ask for a change to this PR…",
  committed: "Ask for a follow-up…",
  afresh: "Message the agent…",
};

export function RestingComposer({
  source,
  rest,
  asked,
  requests,
  reading,
  buttons,
  refusal,
  discards,
  end,
}: {
  source: ChatSource;
  rest: Rest;
  /** What a draft's agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** What its agent asked to do in fact; answering starts the chat's next run. */
  requests: Schemas["ChatRequests"] | undefined;
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
  /** What sends the answer a draft proposes, or ends it when its agent offers to. */
  buttons: (() => ReactNode) | undefined;
  /** Why the API refused it. */
  refusal: Error | null;
  /** The draft holds something Discard deletes. */
  discards: boolean;
  /** End chat, when the draft has nothing to write or send. */
  end: ReactNode;
}) {
  const { project, restart } = source;
  const choices = useQuery({
    ...runChoicesQuery(source.runId ?? ""), // the session's pick: the next one starts on it
    enabled: source.offers,
  });
  const { composing, attached, picked, setPicked, type, send, message } = useRestart(source, rest);
  const draft = rest === "draft";
  const after = draft ? buttons?.() : undefined;
  return (
    <Composer
      commandsOf={source.offers ? project : undefined}
      value={composing}
      attached={attached}
      max={restart.max}
      onChange={type}
      onSend={send}
      asking={
        draft
          ? {
              questions: asked,
              reading,
              sent: message === "sent",
              refused: message === "refused",
              onAnswer: (answers) => {
                send("", answers);
              },
            }
          : undefined
      }
      acting={source.runId ? { runId: source.runId, requests, switches: draft } : undefined}
      canSend
      sending={restart.isPending}
      sendPrimary={rest !== "in_review" && !after}
      after={after}
      placeholder={PLACEHOLDERS[rest]}
      error={
        restart.error ? (
          <ActionError error={restart.error} what="start the session" />
        ) : (
          <ActionError error={refusal} />
        )
      }
      discard={
        draft && discards && <DiscardButton discard={source.discard} label="Discard draft" />
      }
      end={draft && end}
      model={source.offers ? { choices: choices.data, picked, onPick: setPicked } : undefined}
      beside={
        rest === "committed" && (
          <NewChatButton project={project} size="default" variant="secondary" />
        )
      }
    />
  );
}
