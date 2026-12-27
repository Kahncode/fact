import type { Schemas } from "@/api/client";
import type { SessionState } from "@/components/plan/plan-header";

// An AI edit's state in its header once no run goes (docs/spec/ui-chats.md, Once the PR is open): its PR in review,
// merged or closed.

type Edit = Schemas["CurrentEdit"];

/** The header's state once no run goes and the edit opened its PR: in review, merged or closed. */
export function prState(edit: Pick<Edit, "pr">): SessionState | undefined {
  if (!edit.pr) return undefined;
  if (edit.pr.state === "merged") return { status: "passed", words: "Merged" };
  if (edit.pr.state === "closed") return { status: "queued", words: "Closed" };
  return { status: "waiting", words: "In review" };
}

/** Whether Send starts a new edit: none started yet, or the last one was discarded (it ended without a PR). */
export function startsAfresh(edit: Edit): boolean {
  return edit.state === "none" || (edit.state === "ended" && !edit.pr);
}
