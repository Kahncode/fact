import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useStartGateChat } from "@/api/gate-chat-queries";
import { LIMITS } from "@/api/limits";
import { usePrepareOnOpen } from "@/api/prepare-queries";
import { AskedRow } from "@/components/gate-chat/asked-row";
import { Composer } from "@/components/plan/composer";
import { DiscardButton } from "@/components/plan/session-actions";
import { FirstMessage } from "@/components/plan/session-view";
import { Empty } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";
import { useReadOnly } from "@/lib/access";

// A gate's chat before its first message, and after its run ended while the gate still waits (docs/spec/ui-chats.md,
// A chat on a task or a gate): Chat opened its page and started nothing. The session is prepared as the page opens, and
// Send starts the chat's run with the message as its first turn's prompt (`POST /runs/{id}/gates/{gate}/chat`).

type GateChatOut = Schemas["GateChat"];

const PLACEHOLDER = "Message the agent…";

/** Send's request, ready for a composer: the text is kept until the chat's run takes over the page. */
function useStart(chat: GateChatOut) {
  const start = useStartGateChat();
  const [composing, setComposing] = useState("");
  const readOnly = useReadOnly();
  usePrepareOnOpen(
    chat.project,
    { chat: "gate", runId: chat.gate_run_id, gateId: chat.gate_id },
    chat.gate_open && !readOnly,
  );
  const send = (text: string, answers: QuestionAnswer[] = []) => {
    setComposing(text);
    start.mutate({ runId: chat.gate_run_id, gateId: chat.gate_id, message: text, answers });
  };
  return { start, composing, setComposing, send };
}

/** The gate's chat with no run yet: what the gate asks, and the composer whose Send starts it. */
export function GateFirstMessage({
  chat,
  title,
  crumbs,
}: {
  chat: GateChatOut;
  title: string;
  crumbs: ReactNode;
}) {
  const { start, composing, setComposing, send } = useStart(chat);
  return (
    <FirstMessage
      project={chat.project}
      title={title}
      crumbs={crumbs}
      value={composing}
      max={LIMITS.GateChatIn.message}
      onChange={setComposing}
      onSend={send}
      pending={start.isPending}
      error={start.error}
      discard={false}
      lead={chat.question && <AskedRow question={chat.question} />}
      empty={
        !chat.question && (
          <Empty title="The run asks" sketch="cups" size="section">
            Talk it through before you answer.
          </Empty>
        )
      }
      placeholder={PLACEHOLDER}
      commit={null}
      panel={undefined}
    />
  );
}

/**
 * Once the chat's run ended while its gate waits: a composer whose Send starts a new run, which takes over the plan it
 * left (Discard draft beside it); nothing once it closed.
 */
export function GateEnded({
  chat,
  asked,
  reading,
  buttons,
}: {
  chat: GateChatOut;
  /** The buttons that send the answer the chat proposes, when it does. */
  buttons?: ReactNode;
  /** What the agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
}) {
  const { start, composing, setComposing, send } = useStart(chat);
  if (!chat.gate_open) return null;
  return (
    <Composer
      project={chat.project}
      value={composing}
      max={LIMITS.GateChatIn.message}
      onChange={setComposing}
      onSend={send}
      asking={{
        questions: asked,
        reading,
        sent: start.isPending || start.isSuccess,
        refused: start.isError,
        onAnswer: (answers) => {
          send("", answers);
        },
      }}
      canSend
      sending={start.isPending}
      sendPrimary={!buttons}
      after={buttons}
      placeholder={PLACEHOLDER}
      error={<ActionError error={start.error} what="start the chat" />}
      discard={
        chat.holds_plan && (
          <DiscardButton project={chat.project} taskKey={chat.key} label="Discard draft" />
        )
      }
    />
  );
}
