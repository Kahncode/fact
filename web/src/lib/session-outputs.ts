import type { Schemas } from "@/api/client";
import { ANSWER_FIRST } from "@/lib/chat-questions";

// What the session page reads of its run, by variant (docs/spec/ui-chats.md, Planning view; AI edit):
// an output's data, and why AI edit's Open PR is off.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

export function outputData(run: Run | undefined, outputType: Schemas["OutputType"]): unknown {
  return run?.outputs?.find((output) => output.output_type === outputType)?.data;
}

/** Why Commit plan and Open PR are off while the last turn's changes are saved, in the background. */
export const SAVING = "Saving the last turn's changes: this waits until they are saved";

/** Why Open PR is off, or undefined when the session may open its PR. */
export function openPrWhy(live: Session | undefined, stale: boolean): string | undefined {
  if (!live) return "The agent has not started yet";
  if (live.state === "committing") return "The PR is being opened";
  if (live.state !== "waiting" || stale) return "The agent is working: wait for its answer";
  if (live.questions?.length) return ANSWER_FIRST;
  if (live.saving) return SAVING;
  if (live.commit_error != null)
    return "The PR was not opened: Try again, or ask the agent for a change";
  if (live.check_passed == null) return "No change to .fact/ yet";
  if (!live.check_passed) return ".fact/ does not pass its checks yet";
  return live.can_commit ? undefined : "The agent has written no PR title and summary yet";
}
