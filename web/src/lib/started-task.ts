import type { Schemas } from "@/api/client";
import { startedTitle, type StartedChat } from "@/api/started-chats";
import { isSessionTaskKey } from "@/lib/task-key";

/** The task of a chat just started here, as far as it is known before it is read: what its page shows until then. */
export function startedTask(
  key: string,
  { message, isTaskBody }: StartedChat,
): Schemas["TaskDetail"] {
  return {
    key,
    id: key,
    title: isSessionTaskKey(key) ? startedTitle(message) : key,
    state: "planned",
    blocked_by: [],
    labels: [],
    type: "feature",
    complexity: "standard",
    priority: "medium",
    depends_on: [],
    parent: null,
    sub_issues: [],
    url: null,
    failed_runs: 0,
    waits_on_hidden: false,
    hold_detail: "",
    task_hold_detail: "",
    body: isTaskBody ? message : "",
    acceptance_criteria: [],
    can_benchmark: false,
    runs: [],
  };
}
