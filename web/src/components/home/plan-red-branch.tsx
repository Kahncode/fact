import { useNavigate } from "@tanstack/react-router";

import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { NEW_CHAT } from "@/lib/chats";

// Plan, on a red default branch (docs/spec/project-problems.md, Default branch red), of its banner line.

/**
 * Plan opens a new chat with the failed checks prefilled in the composer, editable, and starts nothing: the person's
 * Send does (docs/spec/ui-chats.md, A chat on a task or a gate). With the person's agent, its prompt holds them.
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
  const navigate = useNavigate();
  const message = `${title}. Find the cause and plan the fix.`;
  const plan = useAgentStart({
    label: "Plan",
    project,
    chat: { chat: "plan", message, attached: { source: "the failed checks", text: detail } },
    inFact: () => {
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project, key: NEW_CHAT },
        state: { message: `${message}\n\n${detail}` },
      });
    },
  });
  return <AgentSplitButton label="Plan" start={plan} size="sm" variant="secondary" />;
}
