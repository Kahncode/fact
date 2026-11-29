import type { Schemas } from "@/api/client";

// Why a ready task does not start now (`fact.core.scheduler.Hold`), in a few words: Home's "Up next" and the Tasks
// page.

export const HOLD_LABELS: Record<Schemas["Hold"], string> = {
  paused: "Project paused",
  needs_human: "Needs a person",
  dependency: "Waits on a dependency",
  parent: "Parent not ready",
  failure_cap: "Failed too often",
  cap: "Runner pool full",
  usage: "Usage limit",
  incompatible: "Incompatible fact version",
};

/** The order the Tasks page lists held tasks' groups in: what a person can release first. */
export const HOLD_ORDER: readonly Schemas["Hold"][] = [
  "needs_human",
  "failure_cap",
  "dependency",
  "parent",
  "paused",
  "usage",
  "cap",
  "incompatible",
];
