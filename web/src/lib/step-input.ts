import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery } from "@/api/run-queries";

// What a step attempt received. The worker records it on the step's row at its start (`StepOut.inputs`: an agent
// step's context values, harness, model and prompt; a Script step's argv and input; a check's commands; a gate's kind
// and details), with an agent step's rendered prompt in the artifact `prompt_artifact` names (and a Script input too
// large for the row in `input_artifact`). A step recorded before inputs were (`inputs` null) falls back to the files
// the worker stored then beside its log: `prompt.md` for an agent step, `input.json` for a Script step.

type Step = Schemas["StepOut"];

const LIVE_POLL_MS = 5_000; // a running step's file is uploaded as it starts

export interface StepInput {
  format: "markdown" | "json";
  text: string;
}

export interface StepInputs {
  /** The structured inputs on the row, less the artifact references they carry. */
  fields: Record<string, unknown> | undefined;
  /** The prompt or input file, once read. */
  file: StepInput | undefined;
}

const ARTIFACT_FIELDS: Record<string, StepInput["format"]> = {
  prompt_artifact: "markdown",
  input_artifact: "json",
};

/** Whether the step has anything for its Inputs tab to show. */
export function hasInputs(inputs: StepInputs): boolean {
  return inputs.fields !== undefined || inputs.file !== undefined;
}

/** Where the attempt's file is in the artifact store (`runs/<run>/<stage>/<attempt>/<name>`). */
export function artifactKey(step: Step, name: string): string {
  return ["runs", step.run_id, step.stage_id, String(step.attempt), name].join("/");
}

/** The artifact holding the step's prompt or input, and how to show it; undefined when it has none. */
function inputFile(step: Step): { key: string; format: StepInput["format"] } | undefined {
  if (step.inputs) {
    for (const [field, format] of Object.entries(ARTIFACT_FIELDS)) {
      const key = step.inputs[field];
      if (typeof key === "string") return { key, format };
    }
    return undefined;
  }
  if (step.kind === "agent") return { key: artifactKey(step, "prompt.md"), format: "markdown" };
  if (step.kind === "shell") return { key: artifactKey(step, "input.json"), format: "json" };
  return undefined;
}

function shownFields(step: Step): Record<string, unknown> | undefined {
  if (!step.inputs) return undefined;
  const fields = Object.entries(step.inputs).filter(([key]) => !(key in ARTIFACT_FIELDS));
  return fields.length > 0 ? Object.fromEntries(fields) : undefined;
}

/** The step's inputs: the row's fields at once, its file once read; both undefined when it has none. */
export function useStepInputs(step: Step): StepInputs {
  const file = inputFile(step);
  const live = step.status !== "finished";
  const query = useQuery({
    ...artifactTextQuery(file?.key ?? ""),
    enabled: file !== undefined && step.started_at !== null,
    retry: false,
    refetchInterval: (q) => (live && q.state.data === undefined ? LIVE_POLL_MS : false),
  });
  return {
    fields: shownFields(step),
    file: file && query.data !== undefined ? { format: file.format, text: query.data } : undefined,
  };
}
