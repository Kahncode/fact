// Every `runs` query's key is built here, so its second level is a name `@/lib/refresh-groups` knows: one nobody
// registered there fails the type-check.

/** The names that are a run's own read. */
export type OwnRunRead = "detail" | "status" | "scores" | "task" | "artifact";

/** The other names: a chat's reads, and those of many runs. */
export type RunGroupName =
  | "session"
  | "conversation"
  | "gate-chat"
  | "results-chat"
  | "chat-choices"
  | "chat-requests"
  | "chat-count"
  | "chats"
  | "chat-history"
  | "list"
  | "preview"
  | "active"
  | "improve"
  | "project-activity";

export type RunsName = OwnRunRead | RunGroupName;

export function runsKey<const Rest extends readonly unknown[]>(name: RunsName, ...rest: Rest) {
  return ["runs", name, ...rest] as const;
}
