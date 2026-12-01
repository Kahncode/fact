import type { Schemas } from "@/api/client";

// What a planning run's checkpoints landed on the default branch (docs/spec/08-planning.md, Spec and backlog edits):
// each `checkpoint` step records, per repository it pushed, the head, the commits and their diff (`outputs.landed`,
// `fact.worker.landing`). The conversation notes each push; the Spec tab shows them with their diffs.

export interface Landing {
  /** When it was pushed: its checkpoint step's end. */
  at: string;
  repo: string;
  head: string;
  commits: { sha: string; subject: string }[];
  diff: string;
}

function landed(value: unknown): Omit<Landing, "at">[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (item): item is Omit<Landing, "at"> =>
      typeof item === "object" &&
      item !== null &&
      typeof (item as Landing).repo === "string" &&
      typeof (item as Landing).head === "string",
  );
}

/** Every push the run's checkpoints made, oldest first. */
export function landings(run: Schemas["RunDetail"] | undefined): Landing[] {
  return (run?.steps ?? [])
    .filter((step) => step.stage_id === "checkpoint")
    .flatMap((step) =>
      landed(step.outputs?.landed).map((item) => ({
        ...item,
        commits: Array.isArray(item.commits) ? item.commits : [],
        diff: typeof item.diff === "string" ? item.diff : "",
        at: step.ended_at ?? step.started_at ?? run?.created_at ?? "",
      })),
    );
}
