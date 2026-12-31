import type { ResultsAbout } from "@/api/results-chat-queries";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { OutsideSheet } from "@/components/header-actions";
import { ActionError } from "@/components/ui/action-error";

// What opens a chat on results (docs/spec/experiments.md, A chat on the results): Chat on the page of a comparison, an
// experiment or a benchmark task, and the next steps of a report, each opening that chat with its request sent.

export function ResultsChatButton({
  project,
  about,
  label = "Chat",
  message = "",
  prompt,
  variant = "secondary",
  size,
  disabled = false,
}: {
  project: string;
  about: ResultsAbout;
  label?: string;
  /** What the click asks; "": Chat's own, which an open chat is not sent. */
  message?: string;
  /** What the prompt for the person's agent is written from, when not from the results alone. */
  prompt?: ChatSubject;
  variant?: "default" | "secondary";
  size?: "sm";
  disabled?: boolean;
}) {
  const chat = useChatStart(project);
  const start = useAgentStart({
    label,
    project,
    chat: prompt ?? { chat: "results", ...about, ...(message && { ask: message }) },
    inFact: () => {
      chat.start({ chat: "results", ...about }, message);
    },
  });
  const button = (
    <AgentSplitButton
      label={label}
      start={start}
      variant={variant}
      {...(size && { size })}
      disabled={disabled}
      pending={chat.pending}
    />
  );
  return (
    <>
      {button}
      <OutsideSheet>
        <ActionError error={chat.error} what="open the chat" className="basis-full" />
      </OutsideSheet>
    </>
  );
}
