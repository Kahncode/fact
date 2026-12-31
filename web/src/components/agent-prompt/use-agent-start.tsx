import { useState, type ReactNode } from "react";

import { AgentPromptDialog } from "@/components/agent-prompt/agent-prompt-dialog";
import { useChatOff } from "@/components/agent-prompt/chat-off";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { rememberChatPlace, useChatPlace, type ChatPlace } from "@/lib/chat-place";

// How a chat starts, for its `AgentSplitButton` and for what does the same as its main part (a shortcut).

export interface AgentStart {
  /** What the main part does now. */
  place: ChatPlace;
  /** Why fact cannot run the chat now. */
  off: string | undefined;
  /** Start the chat: at `picked`, which is remembered, else where the main part does. */
  start: (picked?: ChatPlace) => void;
  /** The prompt's dialog, while it is open. */
  dialog?: ReactNode;
}

/** Where the main part of a chat's button starts it: the remembered choice, while fact can run the chat. */
export function useMainPlace(project: string, edits = false) {
  const remembered = useChatPlace();
  const off = useChatOff(project, edits);
  const place: ChatPlace = off ? "your_agent" : remembered;
  return { place, off };
}

/** How a chat about `chat` starts: `inFact` opens or runs it in fact, the prompt's dialog otherwise. */
export function useAgentStart({
  label,
  project,
  chat,
  edits = false,
  inFact,
}: {
  label: string;
  project: string;
  /** What the prompt for the person's agent is written from. */
  chat: ChatSubject;
  /** In fact it is the project's AI edit. */
  edits?: boolean;
  inFact: () => void;
}): AgentStart {
  const { place, off } = useMainPlace(project, edits);
  const [open, setOpen] = useState(false);
  return {
    place,
    off,
    start: (picked) => {
      if (picked) rememberChatPlace(picked);
      if ((picked ?? place) === "fact") inFact();
      else setOpen(true);
    },
    dialog: open && (
      <AgentPromptDialog
        title={label}
        project={project}
        chat={chat}
        onClose={() => {
          setOpen(false);
        }}
      />
    ),
  };
}
