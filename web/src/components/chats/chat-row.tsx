import { CHAT_STATES, workflowTag, type Chat } from "@/components/chats/model";
import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { StatusDot } from "@/components/ui/status-dot";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// One row of the Chats list (docs/spec/ui-chats.md, Chats; DESIGN.md, Components: Chat row): its state's
// dot, the title (bold while unread), the state's word, the last message's first lines, then its age and tags at the
// right: `plan` or `AI edit`, and on Home the project. The opened row is a soft sage, hover a light fill.
// On a narrow window the title is whole, and one line under the message holds the state, the tags and the age.

const STATE_TEXT: Record<Chat["state"], string> = {
  answering: "text-status-running",
  your_turn: "text-ink",
  ready_to_commit: "text-status-passed",
  ready_for_pr: "text-status-passed",
  in_review: "text-ink",
  draft: "text-ink-muted",
};

function NarrowBody({ chat, showProject }: { chat: Chat; showProject: boolean }) {
  return (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
      <span className={cn("text-sm wrap-anywhere text-ink", chat.unread && "font-semibold")}>
        {chat.title}
      </span>
      <span className="line-clamp-2 text-xs wrap-anywhere text-ink-muted">{chat.last_message}</span>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className={cn("font-medium", STATE_TEXT[chat.state])}>
          {CHAT_STATES[chat.state].word}
        </span>
        {showProject && <Tag muted>{chat.project}</Tag>}
        <Tag muted>{workflowTag(chat)}</Tag>
        <RelativeTime value={chat.last_at} />
      </span>
    </span>
  );
}

export function ChatRow({
  chat,
  showProject,
  opened,
  onOpen,
}: {
  chat: Chat;
  /** Home's list spans projects: each row names its project. */
  showProject: boolean;
  opened: boolean;
  onOpen: () => void;
}) {
  const narrow = useNarrow();
  const state = CHAT_STATES[chat.state];
  return (
    <li>
      <button
        type="button"
        data-row-link=""
        data-chat={chat.key}
        aria-current={opened ? "true" : undefined}
        onClick={onOpen}
        className={cn(
          "flex w-full min-w-0 items-start gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-paper-sunken/60 focus-visible:bg-paper-sunken/60 focus-visible:shadow-[inset_3px_0_0_var(--color-sage)] focus-visible:outline-none",
          opened && "bg-sage-soft hover:bg-sage-soft",
        )}
      >
        <StatusDot status={state.status} size={8} pulse={state.pulse === true} className="mt-1.5" />
        {narrow ? (
          <NarrowBody chat={chat} showProject={showProject} />
        ) : (
          <>
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className={cn("truncate text-sm text-ink", chat.unread && "font-semibold")}>
                {chat.title}
              </span>
              <span className={cn("text-xs font-medium", STATE_TEXT[chat.state])}>
                {state.word}
              </span>
              <span className="line-clamp-2 text-xs text-ink-muted">{chat.last_message}</span>
              {showProject && (
                <span className="mt-0.5 flex gap-1">
                  <Tag muted>{chat.project}</Tag>
                  <Tag muted>{workflowTag(chat)}</Tag>
                </span>
              )}
            </span>
            <span className="flex shrink-0 flex-col items-end gap-1 text-xs whitespace-nowrap text-muted-foreground">
              <RelativeTime value={chat.last_at} />
              {!showProject && <Tag muted>{workflowTag(chat)}</Tag>}
            </span>
          </>
        )}
      </button>
    </li>
  );
}
