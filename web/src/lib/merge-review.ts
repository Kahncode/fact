import type { Schemas } from "@/api/client";

type PR = Schemas["RunPR"];

// How a merged change set merged, from its change set output (docs/spec/05-domain-model.md, Terms): fact merged it
// with no person's review, or a maintainer approved it first or a person merged it.

export const MERGE_REVIEW_LABELS: Record<Schemas["Merge"], string> = {
  auto_merged: "Auto merged",
  human_review: "Human review",
};

/** How the change set of these PRs merged; null unless it merged. */
export function mergeReviewOf(prs: readonly PR[]): Schemas["Merge"] | null {
  return prs.find((pr) => pr.merge_review)?.merge_review ?? null;
}
