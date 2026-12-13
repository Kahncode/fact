// The search of a step's output, the log's and the transcript's (`@/components/output/search-box`): where the current
// match is and the move between matches.

/** Where the current match is among `total`, as the box shows it. */
export function matchPosition(at: number, total: number): string {
  return total ? `${String(at + 1)} of ${String(total)}` : "No match";
}

/** The index `by` matches away from `at` among `total`, wrapping at the ends. */
export function stepMatch(at: number, by: number, total: number): number {
  return (((at + by) % total) + total) % total;
}
