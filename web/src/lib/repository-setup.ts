import type { Schemas } from "@/api/client";

// The repository setup checklist (docs/spec/github.md, Repository setup): advice only. A check passes, needs a person
// (`advice`), or is not known (`unknown`); none fails.

export type RepositorySetup = Schemas["RepositorySetup"];
export type SetupCheck = Schemas["SetupCheck"];

/** The check fact fixes itself with Sync labels, on the task repository. */
export const LABELS_CHECK = "labels";
