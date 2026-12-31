import type { ReactNode } from "react";

import type { Notice, NoticeType } from "@/lib/transcript-notices";
import { cn } from "@/lib/utils";

// Something that happened to an agent session rather than in its conversation (a compaction, a rate limit, a retry, a
// background task), one mono 12 px line on a sunken fill: a warning on the waiting tint, an error in the failed colour,
// and an `unknown` one (a native line the harness does not translate yet) dashed, naming its native type. The one
// notice row of the transcript and of planning's live turn (docs/design/components.md, Components).

const GLYPHS: Record<NoticeType, string> = {
  compaction: "⟲",
  rate_limit: "◷",
  api_retry: "↻",
  background_task: "▶",
  unknown: "?",
};

export function NoticeRow({
  notice,
  className,
  mark,
  glyph,
  children,
}: {
  notice: Notice;
  className?: string;
  /** Renders its text (a search's matches marked). */
  mark?: ((text: string) => ReactNode) | undefined;
  /** Replaces its type's glyph; null shows none (a command's notice in a chat's conversation). */
  glyph?: string | null;
  /** Replaces its text, for one that holds a link (what a chat's agent did in fact). */
  children?: ReactNode;
}) {
  const unknown = notice.noticeType === "unknown";
  const text =
    unknown && notice.nativeType ? `Not understood yet: ${notice.nativeType}` : notice.text;
  return (
    <div className={cn("py-1", className)}>
      <div
        data-notice-type={notice.noticeType}
        data-severity={notice.severity}
        className={cn(
          "flex items-baseline gap-2 rounded-md px-2 py-0.5 font-mono text-xs break-words",
          unknown
            ? "border border-dashed border-border text-muted-foreground"
            : notice.severity === "error"
              ? "bg-status-failed/10 text-status-failed"
              : notice.severity === "warning"
                ? "bg-status-waiting/15 text-ink"
                : "bg-paper-sunken text-muted-foreground",
        )}
      >
        {glyph !== null && <span aria-hidden="true">{glyph ?? GLYPHS[notice.noticeType]}</span>}
        <span className="min-w-0">{children ?? (mark ? mark(text) : text)}</span>
      </div>
    </div>
  );
}
