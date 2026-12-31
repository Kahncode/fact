import { useState, type ReactNode, type RefCallback } from "react";
import { flushSync } from "react-dom";

import { Segmented } from "@/components/ui/segmented";
import { ShowChatContext } from "@/lib/chat-head";
import { cn } from "@/lib/utils";

// The session page on a narrow window (docs/spec/ui-chats.md, On a narrow window), and in the popup over a page
// (`ChatPopup`): it fills what the chat's page has of the window (`FillMain`), or the popup, and Chat | Plan at its top shows the conversation with its composer at the bottom edge, or
// the panel, never one under the other. Both stay mounted and laid out, the hidden one `invisible`, so switching keeps
// the conversation's place and what is typed.

/** What the switch calls the panel, and how many things it holds (none for a gate's answer). */
export interface PanelTab {
  label: string;
  count?: number | undefined;
}

const PANE = "absolute inset-0 flex min-w-0 flex-col";

export function NarrowSession({
  about,
  header,
  conversation,
  composer,
  panel,
  tab,
  scrollRef,
}: {
  about: ReactNode;
  header: ReactNode;
  conversation: ReactNode;
  composer: ReactNode;
  panel: ReactNode;
  tab: PanelTab;
  /** The pane that scrolls the conversation: it follows its end (`useFollowEnd`). */
  scrollRef: RefCallback<HTMLElement>;
}) {
  const [picked, setView] = useState<"chat" | "panel">("chat");
  const view = panel == null ? "chat" : picked;
  const showChat = () => {
    // rendered before it returns: an invisible field takes no focus
    flushSync(() => {
      setView("chat");
    });
  };
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {about}
      {panel != null && (
        <div className="flex shrink-0 border-b px-3 py-2">
          <Segmented
            label="Show"
            segments={[
              { id: "chat", label: "Chat" },
              { id: "panel", label: tab.label, count: tab.count },
            ]}
            value={view}
            onChange={setView}
            className="w-full [&>button]:min-h-9 [&>button]:flex-1 [&>button]:justify-center"
          />
        </div>
      )}
      <div className="relative min-h-0 flex-1">
        <div className={cn(PANE, view !== "chat" && "invisible")}>
          <div
            ref={scrollRef}
            data-scroll="conversation"
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3"
          >
            <div className="flex flex-col gap-3">
              {header}
              {conversation}
            </div>
          </div>
          <div className="shrink-0 border-t bg-paper-raised px-3 pt-2.5 pb-[calc(0.625rem+env(safe-area-inset-bottom))] empty:hidden">
            {composer}
          </div>
        </div>
        {panel != null && (
          <div className={cn(PANE, "bg-card", view !== "panel" && "invisible")}>
            <ShowChatContext value={showChat}>{panel}</ShowChatContext>
          </div>
        )}
      </div>
    </div>
  );
}
