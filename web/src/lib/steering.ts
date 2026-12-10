import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// Add instruction's instructions as the run's status query lists them (docs/spec/11-ui-and-notifications.md, Run
// detail): each queued until an agent session has it, then delivered, to the session that was running when it came or
// with the next session's context.

type WorkflowStatus = Schemas["WorkflowStatus"];

export interface RunInstruction {
  key: string;
  text: string;
  author: string;
  delivered: boolean;
  status: Status;
  /** Where it is, for the person: queued, or which step's session has it. */
  where: string;
}

/** Say where an instruction is: still queued, or delivered to which step's session and how. */
function whereOf(item: Schemas["SteeringStatus"]): string {
  if (item.state !== "delivered") return "Queued for the next agent step";
  const step = item.stage_id ?? "the agent";
  return item.delivery === "running_session"
    ? `Delivered to the running ${step} step`
    : `Delivered with the ${step} step's instructions`;
}

/**
 * Every instruction added to the run, in order, with where it is. A run of an older version lists only the queued
 * texts (`instructions`): each is queued.
 */
export function runInstructions(live: WorkflowStatus | undefined): RunInstruction[] {
  if (live === undefined) return [];
  const steering = live.steering ?? [];
  if (steering.length === 0) {
    return (live.instructions ?? []).map((text, index) => ({
      key: `queued-${String(index)}`,
      text,
      author: "",
      delivered: false,
      status: "queued",
      where: "Queued for the next agent step",
    }));
  }
  return steering.map((item) => {
    const delivered = item.state === "delivered";
    return {
      key: item.id,
      text: item.text,
      author: item.author,
      delivered,
      status: delivered ? "passed" : "queued",
      where: whereOf(item),
    };
  });
}
