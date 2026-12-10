import type { Schemas } from "@/api/client";
import type { FileChange } from "@/lib/plan-changes";
import type { Proposal } from "@/lib/proposal";

// What the session page reads of its run, by variant (docs/spec/11-ui-and-notifications.md, Planning view; AI edit):
// an output's data, planning's plan in a few words, and why AI edit's Open PR is off.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

export const CHECK = "fact-check";

export function outputData(run: Run | undefined, type: string): unknown {
  return run?.outputs?.find((output) => output.output_type === type)?.data;
}

export function plural(count: number, word: string): string {
  return `${String(count)} ${word}${count === 1 ? "" : "s"}`;
}

/** The plan in a few words: "1 spec file, 3 new tasks, 1 edited". */
export function planSummary(changes: FileChange[], proposal: Proposal | undefined): string {
  return [
    changes.length > 0 ? plural(changes.length, "spec file") : "",
    proposal?.create.length
      ? `${String(proposal.create.length)} new task${proposal.create.length === 1 ? "" : "s"}`
      : "",
    proposal?.edit.length ? `${String(proposal.edit.length)} edited` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

/** Why Open PR is off, or undefined when the session may open its PR. */
export function openPrWhy(live: Session | undefined, stale: boolean): string | undefined {
  if (!live) return "The agent has not started yet";
  if (live.state === "committing") return "The PR is being opened";
  if (live.state !== "waiting" || stale) return "The agent is working: wait for its answer";
  if (live.check_passed == null)
    return `${CHECK} has not run yet: it runs after the agent's next turn`;
  if (!live.check_passed) return `The last ${CHECK} did not pass`;
  return live.can_commit ? undefined : "The agent has written no PR title and summary yet";
}
