import type { Schemas } from "@/api/client";

// Add instruction's instructions still queued, as the run's status query lists them (docs/spec/ui-runs.md,
// Run detail): the center of the run page shows only these; once an agent step's session takes one, it leaves them
// and shows in that step's Instructions tab (`lib/step-instructions.ts`).

type WorkflowStatus = Schemas["WorkflowStatus"];

export interface QueuedInstruction {
  key: string;
  text: string;
  author: string;
  /** When it was given. */
  at: string;
}

/** The instructions no agent step has taken yet, oldest first. */
export function queuedInstructions(live: WorkflowStatus | undefined): QueuedInstruction[] {
  return (live?.steering ?? [])
    .filter((item) => item.state !== "delivered")
    .map((item) => ({ key: item.id, text: item.text, author: item.author, at: item.at }));
}
