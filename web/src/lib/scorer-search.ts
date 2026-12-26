import type { Schemas } from "@/api/client";

// A scorer's page in the URL (docs/spec/experiments.md, The Improve tab): the score shown and the scored runs' order,
// `?score=ci_fixes&order=lowest`, each left out at its default (the scorer's first score, the latest first).

export const SCORED_ORDERS = [
  "latest",
  "lowest",
  "highest",
] as const satisfies readonly Schemas["ScoredOrder"][];
export type ScoredOrder = (typeof SCORED_ORDERS)[number];

export interface ScorerSearch {
  score?: string | undefined;
  order?: ScoredOrder | undefined;
}

/** Reads the URL's search, dropping what is not a valid value, so a hand-edited URL still loads. */
export function parseScorerSearch(search: Record<string, unknown>): ScorerSearch {
  // the router parses search values as JSON, so a score named `2` arrives as a number
  const score = typeof search.score === "number" ? String(search.score) : search.score;
  const order = SCORED_ORDERS.find((known) => known === search.order);
  return {
    ...(typeof score === "string" && score !== "" && { score }),
    ...(order && order !== "latest" && { order }),
  };
}

/** A scorer's scores in the order they are picked from: its main one, named as the scorer is, then by name. */
export function orderedScores({
  name,
  scores,
}: Pick<Schemas["ScorerOut"], "name" | "scores">): string[] {
  return [...scores.filter((score) => score === name), ...scores.filter((score) => score !== name)];
}
