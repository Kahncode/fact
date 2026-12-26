import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { redBranchMessage } from "@/components/agent-prompt/default-messages";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ActionError } from "@/components/ui/action-error";

// Plan, on a red default branch (docs/spec/project-problems.md, Default branch red), of its banner line and its Inbox
// card.

/**
 * Plan starts a new chat, its default message sent with the click with the failed checks as data, or opens the one
 * still open on the same checks. With the person's agent, its prompt holds them.
 */
export function PlanRedBranch({
  project,
  title,
  detail,
}: {
  project: string;
  /** The problem's title, and its list of failed checks as the API writes it. */
  title: string;
  detail: string;
}) {
  const checks = detail.replace(/\s*This item leaves the inbox[^\n]*$/, "");
  const chat = useChatStart(project);
  const plan = useAgentStart({
    label: "Plan",
    project,
    chat: {
      chat: "plan",
      message: `${title}. Find the cause and plan the fix.`,
      attached: { source: "the failed checks", text: checks },
    },
    inFact: () => {
      chat.start({ chat: "plan" }, redBranchMessage(checks));
    },
  });
  return (
    <>
      <AgentSplitButton
        label="Plan"
        start={plan}
        size="sm"
        variant="secondary"
        pending={chat.pending}
      />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </>
  );
}
