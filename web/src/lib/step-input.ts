import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery } from "@/api/run-queries";
import { STEP_FILE_POLL_MS } from "@/lib/refresh-times";

// What a step attempt received, whole. The worker records it on the step's row at its start (`StepOut.inputs`: an
// agent step's context values, harness, model and prompt; a Script step's argv and input; a check's commands; a gate's
// stage and details), a Script input too large for the row in the artifact `input_artifact` names, and the agent step's
// rendered prompt, exactly as the agent got it, in the artifact `prompt_artifact` names.

type Step = Schemas["StepOut"];

export interface StepInputs {
  /** The structured inputs on the row, less the artifact references they carry. */
  fields: Record<string, unknown> | undefined;
  /** A Script step's input file (JSON), once read. */
  file: string | undefined;
  /** An agent step's rendered prompt (the template filled in, or what a resumed session was woken with), once read. */
  prompt: string | undefined;
}

const ARTIFACT_FIELDS = new Set(["prompt_artifact", "input_artifact"]);

/** Whether the step has anything for its Inputs tab to show (the prompt has a tab of its own). */
export function hasInputs(inputs: StepInputs): boolean {
  return inputs.fields !== undefined || inputs.file !== undefined;
}

/** Where the attempt's file is in the artifact store (`runs/<run>/<stage>/<attempt>/<name>`). */
export function artifactKey(step: Step, name: string): string {
  return ["runs", step.run_id, step.stage_id, String(step.attempt), name].join("/");
}

/** The artifact the row names under `field`; undefined when it names none. */
function artifactOf(step: Step, field: string): string | undefined {
  const key = step.inputs?.[field];
  return typeof key === "string" ? key : undefined;
}

/** An artifact of the attempt, read once it exists: a running step's is uploaded as it starts, so poll till then. */
function useArtifact(step: Step, key: string | undefined): string | undefined {
  const live = step.status !== "finished";
  return useQuery({
    ...artifactTextQuery(key ?? ""),
    enabled: key !== undefined && step.started_at !== null,
    retry: false,
    refetchInterval: (q) => (live && q.state.data === undefined ? STEP_FILE_POLL_MS : false),
  }).data;
}

function shownFields(step: Step): Record<string, unknown> | undefined {
  if (!step.inputs) return undefined;
  const fields = Object.entries(step.inputs).filter(([key]) => !ARTIFACT_FIELDS.has(key));
  return fields.length > 0 ? Object.fromEntries(fields) : undefined;
}

/** The inputs the step's row holds, without its files: all there is once its run's files were deleted. */
export function rowInputs(step: Step): StepInputs {
  return { fields: shownFields(step), file: undefined, prompt: undefined };
}

/** The step's inputs: the row's fields at once, its files once read; all undefined when it has none. */
export function useStepInputs(step: Step): StepInputs {
  const file = useArtifact(step, artifactOf(step, "input_artifact"));
  const prompt = useArtifact(step, artifactOf(step, "prompt_artifact"));
  return { fields: shownFields(step), file, prompt };
}
