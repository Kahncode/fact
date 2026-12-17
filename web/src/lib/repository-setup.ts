import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// The repository setup checklist (docs/spec/github.md, Repository setup): advice only. Each check's status
// drawn as one of the design's five: `advice` needs a person (waiting), `unknown` is not known (queued); none fails.

export type RepositorySetup = Schemas["RepositorySetup"];
export type SetupCheck = Schemas["SetupCheck"];

export const SETUP_STATUS: Record<SetupCheck["status"], Status> = {
  passed: "passed",
  advice: "waiting",
  unknown: "queued",
};

export const SETUP_STATUS_LABELS: Record<SetupCheck["status"], string> = {
  passed: "Passed",
  advice: "Advice",
  unknown: "Unknown",
};

/** The check fact fixes itself with Sync labels, on the task repository. */
export const LABELS_CHECK = "labels";
