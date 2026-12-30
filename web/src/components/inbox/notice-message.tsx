import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import type { Notification } from "@/components/inbox/model";
import { LinkifiedText } from "@/components/linkified-text";
import { Markdown } from "@/components/markdown";
import { ActionError } from "@/components/ui/action-error";
import { Callout } from "@/components/ui/callout";

// What a workflow tells (docs/spec/ui-inbox.md, What a workflow tells): its body as formatted text and, when it offers
// one, the button that starts a chat, read or not.

/** Starts a planning chat with the notification's message, or opens the one still open on the same. */
function NoticeChat({
  project,
  chat: { label, message },
}: {
  project: string;
  chat: NonNullable<Notification["chat"]>;
}) {
  const chat = useChatStart(project);
  const start = useAgentStart({
    label,
    project,
    chat: { chat: "plan", message },
    inFact: () => {
      chat.start({ chat: "plan" }, message);
    },
  });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <AgentSplitButton
        label={label}
        start={start}
        size="sm"
        variant="secondary"
        pending={chat.pending}
      />
      <ActionError error={chat.error} what="start the chat" className="basis-full" />
    </div>
  );
}

/** The notification's message; `title` where the pane's heading is not its own. */
export function NoticeMessage({
  item,
  project,
  title,
}: {
  item: Notification;
  project: string | undefined;
  title: string;
}) {
  const body = item.body.trim();
  const chat = project ? item.chat : undefined;
  if (!title && !body && !chat) return null;
  return (
    <Callout icon={null}>
      <div className="flex min-w-0 flex-col gap-3">
        {title && (
          <p className="reading font-medium">
            <LinkifiedText text={title} />
          </p>
        )}
        {body && <Markdown text={body} project={project} />}
        {project && chat && <NoticeChat project={project} chat={chat} />}
      </div>
    </Callout>
  );
}
