import type { Schemas } from "@/api/client";

type QueueGroup = Schemas["QueueGroup"];
export type HeldGroup = Exclude<QueueGroup, "asking" | "running" | "paused" | "next">;

/** The Queue view's held groups (docs/spec/ui-tasks.md, Queue) and their headings. */
export const HELD_TITLES: Record<HeldGroup, string> = {
  needs_you: "Needs you",
  waiting: "Waiting on other tasks",
  open_sub_issues: "Parents with open sub-issues",
  parent_not_ready: "Parent not ready",
  chat_open: "Chat open",
  budget: "Paused",
  incompatible: "Incompatible fact version",
  factory: "Held by a factory problem",
  not_started: "Not started yet",
};

/** Whether the group holds its tasks from starting. */
export function isHeldGroup(group: QueueGroup): group is HeldGroup {
  return group in HELD_TITLES;
}
