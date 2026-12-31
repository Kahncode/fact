import type { EndingName, ResultsAbout, ResultsChat } from "@/api/results-chat-queries";
import type { IconName } from "@/lib/icons";

// What the pieces of a chat on results share (docs/spec/experiments.md, A chat on the results): its key, and its
// endings' names and icons.

const RESULTS_KEY =
  /^fact:[^/]+\/results-(comparison|experiment|benchmark)\.([a-z0-9][a-z0-9_-]*)\.[1-9]\d*$/;

/** What a results chat is about, from its task key; none for any other key. */
export function resultsOfChatKey(key: string): ResultsAbout | undefined {
  const found = RESULTS_KEY.exec(key);
  return found?.[1] && found[2]
    ? { subject: found[1] as ResultsAbout["subject"], name: found[2] }
    : undefined;
}

export const ENDINGS: Record<EndingName, { label: string; icon: IconName; changes: boolean }> = {
  ship: { label: "Ship", icon: "done", changes: true },
  try_live: { label: "Try on live runs", icon: "runs", changes: true },
  run_more: { label: "Run more", icon: "start", changes: false },
  drop: { label: "Drop", icon: "drop", changes: true },
  compare: { label: "Compare", icon: "compare", changes: false },
  run: { label: "Run", icon: "start", changes: false },
};

/** Whether the ending taken started runs, which ended the chat. */
export function endedInRuns({ state, taken }: Pick<ResultsChat, "state" | "taken">): boolean {
  return state === "ended" && taken != null && !ENDINGS[taken.name].changes;
}
