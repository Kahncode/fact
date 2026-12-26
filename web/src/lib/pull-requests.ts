import type { Schemas } from "@/api/client";

type Run = Schemas["RunOut"];
type PR = Schemas["RunPR"];

type ChangeSetState = Schemas["ChangeSetState"];

// The PRs a run opened, from its change set output (a task's page reads runs without the run page's `prs`).

const CHANGE_SET_STATES: Record<ChangeSetState, true> = { open: true, merged: true, closed: true };

/** An output's state is any text: each output type has its own. */
function isChangeSetState(state: string | null): state is ChangeSetState {
  return state !== null && Object.hasOwn(CHANGE_SET_STATES, state);
}

function isPullRequest(value: unknown): value is Pick<PR, "repo" | "number" | "url"> {
  if (typeof value !== "object" || value === null) return false;
  const pr = value as Record<string, unknown>;
  return typeof pr.repo === "string" && typeof pr.number === "number" && typeof pr.url === "string";
}

/** The PRs of a run's change set, with the change set's state; outputs take any data, so a malformed one has none. */
export function runPullRequests(run: Pick<Run, "outputs">): PR[] {
  return (run.outputs ?? [])
    .filter((output) => output.output_type === "change_set")
    .flatMap((output) => {
      const prs: unknown = output.data.prs;
      const state = isChangeSetState(output.state) ? output.state : null;
      return Array.isArray(prs)
        ? prs.filter(isPullRequest).map((pr) => ({ ...pr, state, merge_review: null }))
        : [];
    });
}

/** The open PRs of the task's newest run that has a change set. */
export function openPullRequests(runs: readonly Run[]): PR[] {
  const latest = runs.find((run) => runPullRequests(run).length > 0);
  return latest ? runPullRequests(latest).filter((pr) => pr.state === "open") : [];
}
