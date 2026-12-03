import { useContext, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { LinkifiedText } from "@/components/linkified-text";
import { NeedNotificationType } from "@/components/needs-you/need";
import { Callout } from "@/components/ui/callout";

// The Needs you card (docs/spec/11-ui-and-notifications.md, Inbox): what a task or a run needs from a person, in one
// line, and the actions that do it. The same card in the inbox's opened item, on the task's page, on the run's page
// and in the step's panel, with its need's notification type icon, in the attention Callout's frame.

export function NeedsYouCard({
  reason,
  children,
  body,
  error,
}: {
  /** Why, as one or more full sentences after "Needs you."; text has its links made clickable. */
  reason: ReactNode;
  /** Its buttons, the primary first. */
  children?: ReactNode;
  /** What the person reads or writes before acting: a gate's question and reply, a review's reasons. */
  body?: ReactNode;
  error?: string | undefined;
}) {
  const notificationType = useContext(NeedNotificationType);
  const line = (
    <p className="flex min-w-0 items-center gap-2 wrap-anywhere">
      {notificationType ? (
        <NotificationTypeIcon notificationType={notificationType} className="size-5" />
      ) : (
        <Icon name="gate" className="text-status-waiting" />
      )}
      <span>
        <span className="font-semibold">Needs you.</span>{" "}
        {typeof reason === "string" ? <LinkifiedText text={reason} /> : reason}
      </span>
    </p>
  );
  const buttons = children && <div className="flex flex-wrap gap-2">{children}</div>;
  const alert = error && (
    <p role="alert" className="text-sm text-status-failed">
      {error}
    </p>
  );
  return (
    <section aria-label="Needs you">
      {body ? (
        <Callout tone="attention" icon={null}>
          <div className="flex flex-col gap-2">
            {line}
            {body}
            {buttons}
            {alert}
          </div>
        </Callout>
      ) : (
        // without a body the buttons sit at the line's right, wrapping under it in a narrow column
        <Callout tone="attention" icon={null} actions={buttons}>
          {line}
          {alert}
        </Callout>
      )}
    </section>
  );
}
