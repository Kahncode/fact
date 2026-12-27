import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ActionError } from "@/components/ui/action-error";

// Chat on every gate's card (docs/spec/ui-inbox.md, Answering a gate). In fact it starts the gate's chat in its
// project's Chats, its default message sent with the click, or opens the one already open. With the person's agent, its
// prompt holds the gate and how to send its answer. Secondary, as on a held task's card; for those who may answer the
// gate (`writes`).

export function GateChatButton({
  project,
  gate,
  typed = "",
}: {
  project: string;
  gate: Omit<Extract<ChatSubject, { chat: "gate" }>, "chat">;
  /** What the person wrote in the card's field: sent instead of the default message. */
  typed?: string | undefined;
}) {
  const chat = useChatStart(project);
  const start = useAgentStart({
    label: "Chat",
    project,
    chat: { chat: "gate", ...gate },
    inFact: () => {
      chat.start({ chat: "gate", runId: gate.runId, gateId: gate.gateId }, typed);
    },
  });
  return (
    <>
      <AgentSplitButton
        label="Chat"
        start={start}
        size="sm"
        variant="secondary"
        pending={chat.pending}
      />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </>
  );
}
