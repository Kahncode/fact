import type { Schemas } from "@/api/client";

// The instructions an agent step's session received (docs/spec/11-ui-and-notifications.md, Run detail), for its
// Instructions tab: the step records them on its row (`StepOut.instructions`: those in its context at its start, and
// once it ended those it took while it ran). While it runs, those it took so far come from the run's status query
// (`WorkflowStatus.steering`), so an instruction leaving the queued card shows in its step at once.

type Step = Schemas["StepOut"];
type Received = Schemas["StepInstruction"];

export interface StepInstruction {
  key: string;
  author: string;
  at: string;
  /** Where it was given, for the person. */
  source: string;
  /** How it reached the session, for the person. */
  delivery: string;
  text: string;
}

const SOURCES: Record<Received["source"], string> = {
  next_run: "Instructions for the next run",
  add_instruction: "Add instruction",
};

const DELIVERIES: Record<Received["delivery"], string> = {
  context: "In its context at the start",
  running_session: "Sent while it ran",
};

function shown(item: Received, index: number): StepInstruction {
  return {
    key: `${item.at}-${String(index)}`,
    author: item.author,
    at: item.at,
    source: SOURCES[item.source],
    delivery: DELIVERIES[item.delivery],
    text: item.text,
  };
}

/** Those the running step's session (its stage and attempt) took so far, which its row gets once it ended. */
function takenSoFar(step: Step, steering: readonly Schemas["SteeringStatus"][]): Received[] {
  if (step.status === "finished") return [];
  return steering
    .filter(
      (item) =>
        item.state === "delivered" &&
        item.delivery === "running_session" &&
        item.stage_id === step.stage_id &&
        item.attempt === step.attempt,
    )
    .map((item) => ({
      author: item.author || "unknown",
      at: item.at,
      source: "add_instruction",
      delivery: "running_session",
      text: item.text,
    }));
}

/** Every instruction the step's session received, oldest first; empty when it received none. */
export function stepInstructions(
  step: Step,
  steering: readonly Schemas["SteeringStatus"][] = [],
): StepInstruction[] {
  const recorded = step.instructions ?? [];
  const seen = new Set(recorded.map((item) => `${item.at}\n${item.text}`));
  const live = takenSoFar(step, steering).filter((item) => !seen.has(`${item.at}\n${item.text}`));
  return [...recorded, ...live].map(shown);
}
