import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery } from "@/api/run-queries";

// What a step attempt received, as the worker stores it beside its log: an agent step's rendered prompt
// (`prompt.md`, or the text a resumed session was woken with) and a Script step's input (`input.json`, its
// `FACT_INPUT`). Other kinds, and steps recorded before the worker stored them, have none.

type Step = Schemas["StepOut"];

const LIVE_POLL_MS = 5_000; // a running step's input is uploaded as it starts

export interface StepInput {
  format: "markdown" | "json";
  text: string;
}

/** Where the attempt's file is in the artifact store (`runs/<run>/<stage>/<attempt>/<name>`). */
export function artifactKey(step: Step, name: string): string {
  return ["runs", step.run_id, step.stage_id, String(step.attempt), name].join("/");
}

function inputFile(step: Step): StepInput["format"] | undefined {
  if (step.kind === "agent") return "markdown";
  if (step.kind === "shell") return "json";
  return undefined;
}

/** The step's input once read; undefined while loading or when it has none. */
export function useStepInput(step: Step): StepInput | undefined {
  const format = inputFile(step);
  const key = artifactKey(step, format === "json" ? "input.json" : "prompt.md");
  const live = step.status !== "finished";
  const query = useQuery({
    ...artifactTextQuery(key),
    enabled: format !== undefined && step.started_at !== null,
    retry: false,
    refetchInterval: (q) => (live && q.state.data === undefined ? LIVE_POLL_MS : false),
  });
  return format && query.data !== undefined ? { format, text: query.data } : undefined;
}
