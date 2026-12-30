import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useStartGateChat } from "@/api/gate-chat-queries";
import { LIMITS } from "@/api/limits";
import { usePrepareOnType } from "@/api/prepare-queries";
import { HELP_ANSWER } from "@/components/agent-prompt/default-messages";
import { AskedRow } from "@/components/gate-chat/asked-row";
import { Composer } from "@/components/plan/composer";
import { DiscardButton } from "@/components/plan/session-actions";
import { FirstMessage } from "@/components/plan/first-message";
import { useAttachments } from "@/components/plan/use-attachments";
import { Empty } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";

// A gate's chat not started, opened by its link (Chat on the gate's card starts it with the click), and after its run
// ended while the gate still waits (docs/spec/ui-chats.md, A chat on a task or a gate). Send starts the chat's run with
// the message as its first turn's prompt (`POST /runs/{id}/gates/{gate}/chat`); not started, or once its draft was
// discarded, the field holds the default message.

type GateChatOut = Schemas["GateChat"];

const PLACEHOLDER = "Message the agent…";

/** Send's request, ready for a composer: the text is kept until the chat's run takes over the page. */
function useStart(chat: GateChatOut, first = "") {
  const start = useStartGateChat();
  const attached = useAttachments(chat.project);
  const [composing, setComposing] = useState(first);
  const type = usePrepareOnType(
    chat.project,
    { chat: "gate", runId: chat.gate_run_id, gateId: chat.gate_id },
    setComposing,
  );
  const send = (text: string, answers: QuestionAnswer[] = []) => {
    setComposing(text);
    const files = attached.take();
    start.mutate(
      { runId: chat.gate_run_id, gateId: chat.gate_id, message: text, answers, files },
      {
        onError: () => {
          attached.putBack(files);
        },
      },
    );
  };
  return { start, composing, attached, type, send };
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
  const { start, composing, attached, type, send } = useStart(chat, HELP_ANSWER);
  return (
    <FirstMessage
      project={chat.project}
      title={title}
      crumbs={crumbs}
      value={composing}
      attached={attached}
      max={LIMITS.GateChatIn.message}
      onChange={type}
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
  discarded,
  asked,
  reading,
  buttons,
}: {
  chat: GateChatOut;
  /** Its draft was discarded: the chat starts afresh. */
  discarded: boolean;
  /** The buttons that send the answer the chat proposes, when it does. */
  buttons?: ReactNode;
  /** What the agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
}) {
  const { start, composing, attached, type, send } = useStart(chat, discarded ? HELP_ANSWER : "");
  if (!chat.gate_open) return null;
  return (
    <Composer
      project={chat.project}
      value={composing}
      attached={attached}
      max={LIMITS.GateChatIn.message}
      onChange={type}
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
