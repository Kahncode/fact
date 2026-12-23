import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { Icon } from "@/components/icons";
import { usePlan } from "@/components/tasks/use-plan";
import { Button } from "@/components/ui/button";

// The button that opens a task's chat, wherever it is offered (docs/spec/ui-chats.md, A chat on a task or a gate): its
// page, a held task's card, a filed idea's item. Plan and Chat start one, in fact or with the person's agent; Open chat
// goes back to the one that started in fact, so it is a plain button.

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
}

function StartChat({ project, taskKey, label, variant, size, held }: Required<Props>) {
  const open = usePlan(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "task", taskKey, held },
    inFact: () => {
      open(taskKey);
    },
  });
  return <AgentSplitButton label={label} start={start} variant={variant} size={size} />;
}

export function TaskChatButton({ variant = "secondary", size = "default", ...props }: Props) {
  const open = usePlan(props.project);
  if (props.label !== OPEN_CHAT)
    return <StartChat {...props} held={props.held} variant={variant} size={size} />;
  return (
    <Button
      writes
      variant={variant}
      size={size}
      onClick={() => {
        open(props.taskKey);
      }}
    >
      <Icon name="ai" />
      {props.label}
    </Button>
  );
}
