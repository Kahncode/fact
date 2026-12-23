import type { ReactNode } from "react";

import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { useOpenEdit } from "@/components/settings/use-open-edit";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useAllowed } from "@/lib/access";

// The buttons that start the project's AI edit about something (docs/spec/ui-chats.md, AI edit): Fix with AI, New
// experiment, New scorer. In fact each opens its chat with the first message prefilled, and nothing starts before Send;
// with the person's agent the prompt holds the same. All of AI edit is an admin's.

/** Why AI edit is off for whoever is not an admin of the project: its tooltip. */
export const AI_EDIT_ADMINS =
  "AI edit is for the project's admins: it changes .fact/, which runs on the factory.";

/** `children`, for whoever is not an admin of the project disabled with AI edit's tooltip (a reader keeps its own). */
export function AdminOnly({ children }: { children: (disabled: boolean) => ReactNode }) {
  const { admin, write } = useAllowed();
  if (admin || !write) return children(false);
  // A disabled button shows no tooltip of its own: its focusable wrapper carries it.
  return (
    <Tooltip content={AI_EDIT_ADMINS}>
      <TooltipTarget>{children(true)}</TooltipTarget>
    </Tooltip>
  );
}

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
  /** The first message in fact; undefined while it is not ready (the factory's version not loaded): the button is off. */
  message: string | undefined;
  /** What the prompt is written from; the message without. */
  about?: Omit<Extract<ChatSubject, { chat: "edit" }>, "chat">;
  variant?: "default" | "secondary" | "destructive";
  size?: "default" | "sm";
}) {
  const open = useOpenEdit(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "edit", ...(about ?? (message !== undefined && { message })) },
    inFact: () => {
      open(message);
    },
  });
  return (
    <AdminOnly>
      {(disabled) => (
        <AgentSplitButton
          label={label}
          start={start}
          variant={variant}
          size={size}
          disabled={disabled || message === undefined}
        />
      )}
    </AdminOnly>
  );
}
