import type { TranscriptEvent } from "@/lib/transcript";

// A transcript's `notice` events (`@/lib/transcript`) as the notices its views show.

export type NoticeType = "compaction" | "rate_limit" | "api_retry" | "background_task" | "unknown";
export type NoticeSeverity = "info" | "warning" | "error";

/** Something that happened to a session rather than in its conversation (the harness protocol's `notice`). */
export interface Notice {
  noticeType: NoticeType;
  severity: NoticeSeverity;
  text: string;
  /** An `unknown` notice's native line type, such as `system/vcs_state_changed`. */
  nativeType: string | undefined;
}

const NOTICE_TYPES: readonly NoticeType[] = [
  "compaction",
  "rate_limit",
  "api_retry",
  "background_task",
  "unknown",
];

/** A `notice` event as a notice; an unknown notice type reads as `unknown`, an unknown severity as `info`. */
export function toNotice(event: TranscriptEvent): Notice {
  const noticeType = NOTICE_TYPES.find((t) => t === event.notice_type) ?? "unknown";
  const severity =
    event.severity === "warning" || event.severity === "error" ? event.severity : "info";
  return { noticeType, severity, text: str(event.text) ?? "", nativeType: str(event.native_type) };
}

function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}
