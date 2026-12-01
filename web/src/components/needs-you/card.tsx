import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { LinkifiedText } from "@/components/linkified-text";
import { cn } from "@/lib/utils";

// The Needs you card (docs/spec/11-ui-and-notifications.md, Inbox): what a task or a run needs from a person, in one
// line, and the actions that do it. The same card in the inbox's opened item, on the task's page, on the run's page
// and in the step's panel; framed as Home's banners are.

export function NeedsYouCard({
  reason,
  children,
  body,
  error,
}: {
  /** Why, after "Needs you: ". */
  reason: string;
  /** Its buttons, the primary first. */
  children?: ReactNode;
  /** What the person reads or writes before acting: a gate's question and reply, a review's reasons. */
  body?: ReactNode;
  error?: string | undefined;
}) {
  // the 14rem basis is a width only beside the buttons: in the column it would be a height
  const line = (basis: string) => (
    <p className={cn("flex min-w-0 items-center gap-2.5 wrap-anywhere", basis)}>
      <Icon name="gate" className="text-status-waiting" />
      <span>
        <span className="font-semibold">Needs you</span>: <LinkifiedText text={reason} />
      </span>
    </p>
  );
  const buttons = children && <div className="flex flex-wrap gap-2">{children}</div>;
  return (
    <section
      aria-label="Needs you"
      className="flex flex-col gap-2 rounded-md border border-status-waiting/50 bg-card px-4 py-3 text-sm"
    >
      {body ? (
        <>
          {line("")}
          {body}
          {buttons}
        </>
      ) : (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {line("flex-[1_1_14rem]")}
          {buttons}
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error}
        </p>
      )}
    </section>
  );
}
