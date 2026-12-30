import {
  cameToSomething,
  CHAT_STATES,
  outcomeWord,
  workflowTag,
  type EndedChat,
  type ListedChat,
} from "@/components/chats/model";
import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { StatusDot } from "@/components/ui/status-dot";
import type { ChatState } from "@/lib/chat-state";
import { useNarrow } from "@/lib/narrow";
import { pauseText } from "@/lib/run-wait";
import type { Status } from "@/lib/status";
import { cn } from "@/lib/utils";

// One row of the Chats list (docs/spec/ui-chats.md, Chats; DESIGN.md, Components: Chat row): its state's
// dot, the title (bold while unread), the state's word, what paused it, the last message's first lines, then its age and tags at the
// right: `plan` or `AI edit`, and on Home the project. The opened row is a soft sage, hover a light fill.
// A row of the History is the same, never bold, with how the chat ended in place of its state, and what a search found in
// place of the last message. On a narrow window the title is whole, and one line under the message holds the state, the tags and the age.

const STATE_TEXT: Record<ChatState, string> = {
  answering: "text-status-running",
  your_turn: "text-ink",
  ready_to_commit: "text-status-passed",
  committing_plan: "text-status-running",
  ready_for_pr: "text-status-passed",
  opening_pr: "text-status-running",
  saving_draft: "text-status-running",
  paused: "text-ink-muted",
  in_review: "text-ink",
  draft: "text-ink-muted",
};

/** What a row shows, of a chat or of one that ended. */
interface Shown {
  status: Status;
  pulse: boolean;
  /** Its state's word, or how it ended. */
  word: string;
  /** What paused it. */
  why?: string | undefined;
  tone: string;
  text: string;
  at: string;
  unread: boolean;
}

/** The tone of a chat that ended, by whether it came to something. */
const endedTone = (reached: boolean) => (reached ? "text-status-passed" : "text-ink-muted");

function shownOf(chat: ListedChat | EndedChat): Shown {
  if ("outcome" in chat) {
    const reached = cameToSomething(chat.outcome);
    return {
      status: reached ? "passed" : "queued",
      pulse: false,
      word: outcomeWord(chat),
      tone: endedTone(reached),
      text: chat.passage ?? chat.last_message,
      at: chat.ended_at,
      unread: false,
    };
  }
  const { status, word, pulse = false } = chat.ended ?? CHAT_STATES[chat.state];
  const tone = chat.ended ? endedTone(status === "passed") : STATE_TEXT[chat.state];
  const why = chat.paused ? pauseText(chat.paused) : undefined;
  const { last_message: text, last_at: at, unread } = chat;
  return { status, pulse, word, why, tone, text, at, unread };
}

function NarrowBody({
  chat,
  shown,
  showProject,
}: {
  chat: ListedChat | EndedChat;
  shown: Shown;
  showProject: boolean;
}) {
  return (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
      <span className={cn("text-sm wrap-anywhere text-ink", shown.unread && "font-semibold")}>
        {chat.title}
      </span>
      <span className="line-clamp-2 text-xs wrap-anywhere text-ink-muted">{shown.text}</span>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className={cn("font-medium", shown.tone)}>{shown.word}</span>
        {shown.why && <span className="wrap-anywhere">{shown.why}</span>}
        {showProject && <Tag muted>{chat.project}</Tag>}
        <Tag muted>{workflowTag(chat)}</Tag>
        <RelativeTime value={shown.at} />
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
  chat: ListedChat | EndedChat;
  /** Home's list spans projects: each row names its project. */
  showProject: boolean;
  opened: boolean;
  onOpen: () => void;
}) {
  const narrow = useNarrow();
  const shown = shownOf(chat);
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
        <StatusDot status={shown.status} size={8} pulse={shown.pulse} className="mt-1.5" />
        {narrow ? (
          <NarrowBody chat={chat} shown={shown} showProject={showProject} />
        ) : (
          <>
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className={cn("truncate text-sm text-ink", shown.unread && "font-semibold")}>
                {chat.title}
              </span>
              <span className={cn("text-xs font-medium", shown.tone)}>{shown.word}</span>
              {shown.why && (
                <span className="text-xs wrap-anywhere text-muted-foreground">{shown.why}</span>
              )}
              <span className="line-clamp-2 text-xs text-ink-muted">{shown.text}</span>
              {showProject && (
                <span className="mt-0.5 flex gap-1">
                  <Tag muted>{chat.project}</Tag>
                  <Tag muted>{workflowTag(chat)}</Tag>
                </span>
              )}
            </span>
            <span className="flex shrink-0 flex-col items-end gap-1 text-xs whitespace-nowrap text-muted-foreground">
              <RelativeTime value={shown.at} />
              {!showProject && <Tag muted>{workflowTag(chat)}</Tag>}
            </span>
          </>
        )}
      </button>
    </li>
  );
}
