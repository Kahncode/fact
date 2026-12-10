import type { ReactNode } from "react";

import { LinkifiedText } from "@/components/linkified-text";
import { RelativeTime } from "@/components/relative-time";
import { cn } from "@/lib/utils";

// One instruction a person gave a run: who, when and what else the place it is shown says about it, then its text.
// Long technical text (paths, logs, stack traces) keeps its line breaks and wraps only at them; a line longer than the
// card scrolls sideways inside it, never broken mid-token. The queued card (`QueuedInstructions`) and a step's
// Instructions tab both show this.

export function InstructionCard({
  author,
  at,
  meta,
  text,
  queued = false,
}: {
  author: string;
  at: string;
  /** What the place it is shown says about it beside who and when (its source and delivery in a step). */
  meta?: ReactNode;
  text: string;
  /** Not taken by a step yet: a dashed border. */
  queued?: boolean;
}) {
  return (
    <li
      className={cn(
        "flex min-w-0 flex-col gap-1.5 rounded-md border bg-card px-3 py-2 text-sm",
        queued && "border-dashed",
      )}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">{author || "unknown"}</span>
        <RelativeTime value={at} />
        {meta}
      </div>
      <div data-instruction-text className="overflow-x-auto pb-1 whitespace-pre">
        <LinkifiedText text={text} />
      </div>
    </li>
  );
}
