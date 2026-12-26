import { useNavigate } from "@tanstack/react-router";

import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";

// The button of a task's chat, wherever it is offered (docs/spec/ui-chats.md, A chat on a task or a gate): its page, a
// held task's card, a filed idea's item. Plan and Chat start one, in fact, its default message sent with the click, or
// with the person's agent; Open chat goes back to the one that started in fact, so it is a plain button.

export const OPEN_CHAT = "Open chat";

interface Props {
  project: string;
  taskKey: string;
  /** Plan, Chat or Open chat (`planLabel`). */
  label: string;
  variant?: "default" | "secondary";
  size?: "default" | "sm";
  /** Why the task waits for a person, which its prompt holds. */
  held?: string | undefined;
  /** What the person wrote in the card's field: sent instead of the default message. */
  typed?: string | undefined;
}

function StartChat({
  project,
  taskKey,
  label,
  variant = "secondary",
  size = "default",
  held,
  typed,
}: Props) {
  const chat = useChatStart(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "task", taskKey, held },
    inFact: () => {
      chat.start({ chat: "task", taskKey }, typed);
    },
  });
  return (
    <>
      <AgentSplitButton
        label={label}
        start={start}
        variant={variant}
        size={size}
        pending={chat.pending}
      />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </>
  );
}

export function TaskChatButton(props: Props) {
  const navigate = useNavigate();
  const { project, taskKey, variant = "secondary", size = "default" } = props;
  if (props.label !== OPEN_CHAT) return <StartChat {...props} />;
  return (
    <Button
      writes
      variant={variant}
      size={size}
      onClick={() => {
        void navigate({ to: "/projects/$project/chats/$key", params: { project, key: taskKey } });
      }}
    >
      <Icon name="ai" />
      {props.label}
    </Button>
  );
}
