import type { TranscriptEvent } from "@/lib/transcript";

// A transcript's `notice` events (`@/lib/transcript`) as the notices its views show.

export type NoticeType = "compaction" | "rate_limit" | "api_retry" | "background_task" | "unknown";
export type NoticeSeverity = "info" | "warning" | "error";

/** A `background_task` notice's task, as its start or end left it (the harness protocol's `background_task`). */
export interface NoticeTask {
  taskId: string;
  taskType: "command" | "agent" | "monitor" | "other";
  taskStatus: "started" | "completed" | "failed" | "stopped";
  description: string;
  /** The call that started it. */
  toolCallId: string | undefined;
}

/** Something that happened to a session rather than in its conversation (the harness protocol's `notice`). */
export interface Notice {
  noticeType: NoticeType;
  severity: NoticeSeverity;
  text: string;
  /** An `unknown` notice's native line type, such as `system/vcs_state_changed`. */
  nativeType: string | undefined;
  backgroundTask?: NoticeTask | undefined;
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
  return {
    noticeType,
    severity,
    text: str(event.text) ?? "",
    nativeType: str(event.native_type),
    backgroundTask: toTask(event.background_task),
  };
}

const TASK_TYPES: readonly NoticeTask["taskType"][] = ["command", "agent", "monitor", "other"];
const TASK_STATUSES: readonly NoticeTask["taskStatus"][] = [
  "started",
  "completed",
  "failed",
  "stopped",
];

/** Undefined without the task's id or a status known here: the notice stays a plain row. */
function toTask(value: unknown): NoticeTask | undefined {
  if (!value || typeof value !== "object") return undefined;
  const task = value as Record<string, unknown>;
  const taskId = str(task.task_id);
  const taskStatus = TASK_STATUSES.find((s) => s === task.task_status);
  if (!taskId || !taskStatus) return undefined;
  return {
    taskId,
    taskType: TASK_TYPES.find((t) => t === task.task_type) ?? "other",
    taskStatus,
    description: str(task.description) ?? "",
    toolCallId: str(task.tool_call_id),
  };
}

function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}
