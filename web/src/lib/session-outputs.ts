import type { Schemas } from "@/api/client";
import type { KeyValueRow } from "@/components/ui/key-value";
import type { FileChange } from "@/lib/plan-changes";
import { commitCounts, type Proposal } from "@/lib/proposal";

// What the session page reads of its run, by variant (docs/spec/ui-chats.md, Planning view; AI edit):
// an output's data, what planning's commit writes, and why AI edit's Open PR is off.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

export const CHECK = "fact-check";

export function outputData(run: Run | undefined, type: string): unknown {
  return run?.outputs?.find((output) => output.output_type === type)?.data;
}

export function plural(count: number, word: string): string {
  return `${String(count)} ${word}${count === 1 ? "" : "s"}`;
}

/** What a commit writes, as the guide's rows: its commit, its spec files, its tasks, its own task when superseded. */
export function commitRows(
  changes: FileChange[],
  proposal: Proposal | undefined,
  sessionKey: string,
): KeyValueRow[] {
  const rows: KeyValueRow[] = [];
  if (changes.length > 0 && proposal?.commit_title)
    rows.push({ key: "Commit", value: proposal.commit_title });
  rows.push({
    key: "Spec",
    value: changes.length > 0 ? plural(changes.length, "file") : "no change",
    mono: false,
  });
  rows.push({ key: "Tasks", value: taskWords(proposal), mono: false });
  if (proposal?.subject === "supersede")
    rows.push({ key: "Closes", value: `${sessionKey} as not planned`, mono: false });
  return rows;
}

/** "3 new: 1 planned, 2 ready; 1 edited". */
function taskWords(proposal: Proposal | undefined): string {
  if (!proposal) return "none";
  const { create, planned, ready, idea, human } = commitCounts(proposal);
  const states = [
    planned > 0 && `${String(planned)} planned`,
    ready > 0 && `${String(ready)} ready`,
    idea > 0 && plural(idea, "idea"),
    human > 0 && `${String(human)} for a person`,
  ].filter(Boolean);
  return (
    [
      create > 0 && `${String(create)} new: ${states.join(", ")}`,
      proposal.edit.length > 0 && `${String(proposal.edit.length)} edited`,
    ]
      .filter(Boolean)
      .join("; ") || "none"
  );
}

/** Why Commit plan and Open PR are off while the last turn's changes are saved, in the background. */
export const SAVING = "Saving the last turn's changes: this waits until they are saved";

/** Why Open PR is off, or undefined when the session may open its PR. */
export function openPrWhy(live: Session | undefined, stale: boolean): string | undefined {
  if (!live) return "The agent has not started yet";
  if (live.state === "committing") return "The PR is being opened";
  if (live.state !== "waiting" || stale) return "The agent is working: wait for its answer";
  if (live.saving) return SAVING;
  if (live.check_passed == null)
    return `${CHECK} has not run yet: it runs after the agent's next turn`;
  if (!live.check_passed) return `The last ${CHECK} did not pass`;
  return live.can_commit ? undefined : "The agent has written no PR title and summary yet";
}
