// The Projects page's state filter and order, kept in the URL (docs/spec/ui-home.md, The list of projects):
// `?state=paused&sort=cost`.

export const PROJECT_STATES = ["active", "onboarding", "paused"] as const;
export const PROJECT_STATE_LABELS: Record<(typeof PROJECT_STATES)[number], string> = {
  active: "Active",
  onboarding: "Onboarding",
  paused: "Paused",
};

/** The largest first, but the name's. */
export const PROJECT_SORTS = ["name", "merged", "failed", "cost"] as const;
export const PROJECT_SORT_LABELS: Record<(typeof PROJECT_SORTS)[number] | "needs", string> = {
  needs: "Needs you first",
  name: "Name",
  merged: "Most merged, 7 days",
  failed: "Most failed runs, 7 days",
  cost: "Highest cost, 7 days",
};

export interface ProjectsSearch {
  /** Every project when omitted. */
  state?: (typeof PROJECT_STATES)[number] | undefined;
  /** Those needing you first when omitted. */
  sort?: (typeof PROJECT_SORTS)[number] | undefined;
}

/** Reads the URL's search, dropping what is not a valid value, so a hand-edited URL still loads. */
export function parseProjectsSearch(search: Record<string, unknown>): ProjectsSearch {
  const state = PROJECT_STATES.find((known) => known === search.state);
  const sort = PROJECT_SORTS.find((known) => known === search.sort);
  return { ...(state && { state }), ...(sort && { sort }) };
}
