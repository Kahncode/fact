import type { Schemas } from "@/api/client";

// What a chat's page reads of its run: an output's data.

type Run = Schemas["RunDetail"];

export function outputData(run: Run | undefined, outputType: Schemas["OutputType"]): unknown {
  return run?.outputs?.find((output) => output.output_type === outputType)?.data;
}
