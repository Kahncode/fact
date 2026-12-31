import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ActionError } from "@/components/ui/action-error";

// The buttons that ask for a change of `.fact/` (docs/spec/ui-chats.md, AI edit): AI edit itself, Fix with AI, New
// experiment, New scorer. In fact each starts a new chat, its default message sent with the click; with the person's
// agent the prompt holds the same.

export function EditButton({
  project,
  label,
  message,
  about,
  variant = "secondary",
  size = "default",
}: {
  project: string;
  label: string;
  /** The message the click sends in fact; undefined while it is not ready (the factory's version not loaded): the button is off. */
  message: string | undefined;
  /** What the prompt for the person's agent is written from. */
  about: Omit<Extract<ChatSubject, { chat: "edit" }>, "chat">;
  variant?: "default" | "secondary" | "destructive";
  size?: "default" | "sm";
}) {
  const started = useChatStart(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "edit", ...about },
    inFact: () => {
      started.start({ chat: "new" }, message);
    },
  });
  return (
    <>
      <AgentSplitButton
        label={label}
        start={start}
        variant={variant}
        size={size}
        disabled={message === undefined}
        pending={started.pending}
      />
      <ActionError error={started.error} what="start the chat" className="basis-full" />
    </>
  );
}
