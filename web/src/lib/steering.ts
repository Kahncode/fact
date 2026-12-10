import type { Schemas } from "@/api/client";

// Add instruction's instructions still queued, as the run's status query lists them (docs/spec/11-ui-and-notifications.md,
// Run detail): the center of the run page shows only these; once an agent step's session takes one, it leaves them
// and shows in that step's Instructions tab (`lib/step-instructions.ts`).

type WorkflowStatus = Schemas["WorkflowStatus"];

export interface QueuedInstruction {
  key: string;
  text: string;
  author: string;
  /** When it was given; unknown for a run of an older version, which lists only the texts. */
  at: string | undefined;
}

/** The instructions no agent step has taken yet, oldest first. */
export function queuedInstructions(live: WorkflowStatus | undefined): QueuedInstruction[] {
  if (live === undefined) return [];
  const steering = live.steering ?? [];
  if (steering.length === 0) {
    return (live.instructions ?? []).map((text, index) => ({
      key: `queued-${String(index)}`,
      text,
      author: "",
      at: undefined,
    }));
  }
  return steering
    .filter((item) => item.state !== "delivered")
    .map((item) => ({ key: item.id, text: item.text, author: item.author, at: item.at }));
}
