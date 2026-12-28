import { useContext, type ReactNode } from "react";

import { MoreActions } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { NEED_LOOKS } from "@/components/inbox/model";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { LinkifiedText } from "@/components/linkified-text";
import { MESSAGE_IN_CARD, NeedContext } from "@/components/needs-you/need";
import { ActionError } from "@/components/ui/action-error";
import { Callout } from "@/components/ui/callout";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The Needs you card (docs/spec/ui-inbox.md, Inbox): what a task or a run needs from a person, in one
// line, what was sent about it, and, on a line of their own at the left, the actions that do it. The same card in the inbox's opened item, on the task's page, on the run's page
// and in the step's panel, in the attention Callout's frame. What waits on a person opens with its need, Needs human
// action (a hand) or Needs instruction (a question); anything else with "Needs you." and its notification type's icon.

/**
 * The card's buttons, on a line of their own that wraps. With a Chat, `more` is behind `⋯`, so the answer and Chat stay
 * in view; without one it follows the answer, but on a narrow window, where a button too long for the card also wraps
 * its label.
 */
function CardActions({
  children,
  more,
  chat,
}: {
  children: ReactNode;
  more: ReactNode;
  chat: ReactNode;
}) {
  const narrow = useNarrow();
  const behind = narrow || Boolean(chat);
  return (
    <div
      className={cn(
        "flex flex-wrap gap-2 empty:hidden",
        narrow &&
          "items-center *:h-auto *:min-h-9 *:max-w-full *:shrink *:whitespace-normal [&_button]:min-h-9",
      )}
    >
      {children}
      {!behind && more}
      {chat}
      {behind && more && (
        <MoreActions size="sm" align="start">
          {more}
        </MoreActions>
      )}
    </div>
  );
}

export function NeedsYouCard({
  reason,
  children,
  more,
  chat,
  body,
  error,
}: {
  /** Why, as one or more full sentences after "Needs you."; text has its links made clickable. */
  reason: ReactNode;
  /** The buttons it leads with, the primary first. */
  children?: ReactNode;
  /** Its other buttons, the destructive one last: behind `⋯` beside a Chat or on a narrow window, else in view. */
  more?: ReactNode;
  /** Chat, always the last button in view. */
  chat?: ReactNode;
  /** What the person reads or writes before acting: a gate's question and reply, a review's reasons. */
  body?: ReactNode;
  error?: Error | null | undefined;
}) {
  const need = useContext(NeedContext);
  const lead = need?.human_need ? `${NEED_LOOKS[need.human_need].label}.` : "Needs you.";
  const line = (
    <p className="flex min-w-0 items-center gap-2 wrap-anywhere">
      {need ? (
        <NotificationTypeIcon item={need} className="size-5" />
      ) : (
        <Icon name="gate" className="text-status-waiting" />
      )}
      <span>
        <span className="font-semibold">{lead}</span>{" "}
        {typeof reason === "string" ? <LinkifiedText text={reason} /> : reason}
      </span>
    </p>
  );
  const message = need && MESSAGE_IN_CARD.has(need.notification_type) ? need.body.trim() : "";
  return (
    <section aria-label="Needs you">
      <Callout tone="attention" icon={null}>
        <div className="flex flex-col gap-2">
          {line}
          {message && (
            <p className="reading whitespace-pre-wrap">
              <LinkifiedText text={message} />
            </p>
          )}
          {body}
          <CardActions more={more} chat={chat}>
            {children}
          </CardActions>
          <ActionError error={error} />
        </div>
      </Callout>
    </section>
  );
}
