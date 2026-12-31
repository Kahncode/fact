import { useNavigate } from "@tanstack/react-router";
import { use } from "react";

import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { PopupFrameContext } from "@/lib/chat-frame";
import { NEW_CHAT } from "@/lib/chats";

export const NEW_CHAT_LABEL = "New chat";

/** Opens the empty chat of a project: its page, or, from the chat of the popup, in its place. */
export function useOpenNew() {
  const navigate = useNavigate();
  const popup = use(PopupFrameContext);
  return (project: string) => {
    if (popup) popup.startNew?.();
    else void navigate({ to: "/projects/$project/chats/$key", params: { project, key: NEW_CHAT } });
  };
}

/** How a project's new chat starts, for each button that opens one (New chat, New task). */
export function useNewChat(project: string, label = NEW_CHAT_LABEL) {
  const open = useOpenNew();
  return useAgentStart({
    label,
    project,
    chat: { chat: "plan" },
    inFact: () => {
      open(project);
    },
  });
}
