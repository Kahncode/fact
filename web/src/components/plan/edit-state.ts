import type { Schemas } from "@/api/client";
import type { ChatWord } from "@/lib/chat-state";

// How an AI edit ended, in its header (docs/spec/ui-chats.md, Once the PR is open): its PR merged or closed.

type Edit = Schemas["CurrentEdit"];

/** How the edit ended once its PR did, merged or closed; none before: the chat's state says it. */
export function prEnded(edit: Pick<Edit, "pr">): ChatWord | undefined {
  if (edit.pr?.state === "merged") return { status: "passed", word: "Merged" };
  if (edit.pr?.state === "closed") return { status: "queued", word: "Closed" };
  return undefined;
}

/** Whether Send starts a new edit: none started yet, or the last one was discarded (it ended without a PR). */
export function startsAfresh(edit: Edit): boolean {
  return edit.state === "none" || (edit.state === "ended" && !edit.pr);
}
