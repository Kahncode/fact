import { z } from "astro/zod";

// The shapes of the sample data (src/samples/landing.yaml) that more than one component reads.

/** A run graph's nodes, in order. */
export const GraphNodes = z.array(
  z.object({
    label: z.string(),
    status: z.enum(["not_started", "running", "passed", "failed", "skipped", "waiting"]),
    line: z.string().optional(),
  }),
);
