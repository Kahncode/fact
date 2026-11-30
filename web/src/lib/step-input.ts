import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery } from "@/api/run-queries";

// What a step attempt received, whole. The worker records it on the step's row at its start (`StepOut.inputs`: an
// agent step's context values, harness, model and prompt; a Script step's argv and input; a check's commands; a gate's
// kind and details), a Script input too large for the row in the artifact `input_artifact` names. The agent step's
// rendered prompt (`prompt_artifact`) is its context values filled into the template, so it is not shown again.

type Step = Schemas["StepOut"];

const LIVE_POLL_MS = 5_000; // a running step's file is uploaded as it starts

export interface StepInputs {
  /** The structured inputs on the row, less the artifact references they carry. */
  fields: Record<string, unknown> | undefined;
  /** A Script step's input file (JSON), once read. */
  file: string | undefined;
}

const ARTIFACT_FIELDS = new Set(["prompt_artifact", "input_artifact"]);

/** Whether the step has anything for its Inputs tab to show. */
export function hasInputs(inputs: StepInputs): boolean {
  return inputs.fields !== undefined || inputs.file !== undefined;
}

/** Where the attempt's file is in the artifact store (`runs/<run>/<stage>/<attempt>/<name>`). */
export function artifactKey(step: Step, name: string): string {
  return ["runs", step.run_id, step.stage_id, String(step.attempt), name].join("/");
}

/** The artifact holding a Script step's input too large for the row; undefined when it has none. */
function inputFile(step: Step): string | undefined {
  const key = step.inputs?.input_artifact;
  return typeof key === "string" ? key : undefined;
}

function shownFields(step: Step): Record<string, unknown> | undefined {
  if (!step.inputs) return undefined;
  const fields = Object.entries(step.inputs).filter(([key]) => !ARTIFACT_FIELDS.has(key));
  return fields.length > 0 ? Object.fromEntries(fields) : undefined;
}

/** The step's inputs: the row's fields at once, its file once read; both undefined when it has none. */
export function useStepInputs(step: Step): StepInputs {
  const file = inputFile(step);
  const live = step.status !== "finished";
  const query = useQuery({
    ...artifactTextQuery(file ?? ""),
    enabled: file !== undefined && step.started_at !== null,
    retry: false,
    refetchInterval: (q) => (live && q.state.data === undefined ? LIVE_POLL_MS : false),
  });
  return {
    fields: shownFields(step),
    file: file === undefined ? undefined : query.data,
  };
}
