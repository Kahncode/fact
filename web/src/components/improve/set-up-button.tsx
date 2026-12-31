import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ActionError } from "@/components/ui/action-error";

// New experiment and New scorer (docs/spec/experiments.md, The Improve tab): in fact, a new chat with `message` sent by
// the click, which ends in a `.fact/` PR; with the person's own agent, `prompt`, on changing `.fact/`.

export function SetUpButton({
  project,
  label,
  message,
  prompt,
}: {
  project: string;
  label: string;
  message: string;
  prompt: string;
}) {
  const chat = useChatStart(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "edit", message: prompt },
    inFact: () => {
      chat.start({ chat: "plan" }, message);
    },
  });
  return (
    <>
      <AgentSplitButton label={label} start={start} pending={chat.pending} />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </>
  );
}
