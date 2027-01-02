import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { redBranchMessage } from "@/components/agent-prompt/default-messages";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ActionError } from "@/components/ui/action-error";

// Fix with AI, on a red default branch (docs/spec/project-problems.md, Default branch red), of its banner line.

/**
 * Starts a new chat, its default message sent with the click with the failed checks as data, or opens the one still
 * open on the same checks. With the person's agent, its prompt holds them.
 */
export function FixRedBranch({
  project,
  title,
  detail,
}: {
  project: string;
  /** The problem's title, and its list of failed checks as the API writes it. */
  title: string;
  detail: string;
}) {
  const chat = useChatStart(project);
  const fix = useAgentStart({
    label: "Fix with AI",
    project,
    chat: {
      chat: "plan",
      message: `${title}. Find the cause and plan the fix.`,
      attached: { source: "the failed checks", text: detail },
    },
    inFact: () => {
      chat.start({ chat: "plan" }, redBranchMessage(detail));
    },
  });
  return (
    <>
      <AgentSplitButton
        label="Fix with AI"
        start={fix}
        size="sm"
        variant="destructive"
        pending={chat.pending}
      />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </>
  );
}
