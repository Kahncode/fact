import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import { gateChatQuery } from "@/api/gate-chat-queries";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";

// Chat on every gate's card (docs/spec/ui-inbox.md, Answering a gate). In fact it opens the gate's chat in its project's
// Chats (`/projects/<project>/chats/<key>`), read first to learn where it lives, and starts nothing: the person's first
// message there does. With the person's agent, its prompt holds the gate and how to send its answer. Secondary, as on a
// held task's card; for those who may answer the gate (`writes`).

export function GateChatButton({
  project,
  gate,
}: {
  project: string;
  gate: Omit<Extract<ChatSubject, { chat: "gate" }>, "chat">;
}) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const open = useMutation({
    mutationFn: () => client.query(gateChatQuery(gate.runId, gate.gateId)),
    onSuccess: (chat) =>
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project: chat.project, key: chat.key },
      }),
  });
  const start = useAgentStart({
    label: "Chat",
    project,
    chat: { chat: "gate", ...gate },
    inFact: () => {
      open.mutate();
    },
  });
  return (
    <>
      <AgentSplitButton
        label="Chat"
        start={start}
        size="sm"
        variant="secondary"
        pending={open.isPending}
      />
      {open.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not open the chat: {open.error.message}
        </p>
      )}
    </>
  );
}
