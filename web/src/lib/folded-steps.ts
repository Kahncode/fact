import type { Schemas } from "@/api/client";
import { attemptsOf, inOrder } from "@/lib/step-order";

// The steps of a folded stage (docs/spec/ui-runs.md, Run graph): the framework's push after a writing step, its
// checkpoint, is no stage of any view: not of the graph, the steps table or Insights. It belongs to the step it follows,
// the last one begun before it: its warnings show on that step, and in that step's panel it has a tab only when it warned
// or did not pass.

type Run = Pick<Schemas["RunDetail"], "steps" | "manifest">;
type Step = Schemas["StepOut"];

/** The framework's push just before Open PR, which no manifest lists: part of opening the PR. */
const PUSH = "push";
const OPEN_PR = "open_pr";

/** The ids of the stages no view shows: a manifest's folded ones, and the push before Open PR. */
export function foldedStages(manifest: Run["manifest"] | undefined): ReadonlySet<string> {
  const folded = (manifest ?? []).filter((stage) => stage.place === "folded");
  return new Set([...folded.map((stage) => stage.id), PUSH]);
}

/** Whether a step is folded: a push that did not pass is not, since it is where its run ended. */
function isFolded(step: Step, folded: ReadonlySet<string>): boolean {
  if (step.stage_id === PUSH && step.outcome !== null && step.outcome !== "passed") return false;
  return folded.has(step.stage_id);
}

/** The run's steps a person is shown: all but the folded ones. */
export function shownSteps(run: Run): Step[] {
  const folded = foldedStages(run.manifest);
  return run.steps.filter((step) => !isFolded(step, folded));
}

/** The moves between the stages a person is shown: one to the push goes to Open PR, which always follows it. */
export function shownMoves<Move extends { source: string; target: string }>(
  moves: readonly Move[],
): Move[] {
  return moves
    .filter((move) => move.source !== PUSH)
    .map((move) => (move.target === PUSH ? { ...move, target: OPEN_PR } : move));
}

/** Whether a folded step has something to say. */
function hasTrouble(step: Step): boolean {
  const ended = step.outcome !== null && step.outcome !== "passed";
  return ended || typeof step.outputs?.warning === "string";
}

/** Each folded step's id, with the step it follows; one that follows none is left out. */
export function foldedInto(run: Run): ReadonlyMap<string, Step> {
  const folded = foldedStages(run.manifest);
  const owners = new Map<string, Step>();
  let owner: Step | undefined;
  for (const step of inOrder(run.steps)) {
    if (!isFolded(step, folded)) owner = step;
    else if (owner) owners.set(step.id, owner);
  }
  return owners;
}

/** The step whose node and panel show `step`: the one a folded step follows, else itself. */
export function ownerOf(run: Run, step: Step): Step {
  return foldedInto(run).get(step.id) ?? step;
}

/** A panel's steps: the attempts of the step's stage, first to last, each followed by the steps folded into it that went wrong. */
export function panelSteps(run: Run, step: Step): Step[] {
  const owners = foldedInto(run);
  const owner = owners.get(step.id) ?? step;
  const folded = inOrder(run.steps).filter(
    (other) => owners.has(other.id) && (hasTrouble(other) || other.id === step.id),
  );
  return attemptsOf(run, owner).flatMap((attempt) => [
    attempt,
    ...folded.filter((other) => owners.get(other.id)?.id === attempt.id),
  ]);
}

/** What the steps folded into `step` warned of (`outputs.warning`: a push that failed while the run went on). */
export function foldedWarnings(run: Run, step: Step, owners = foldedInto(run)): string[] {
  return inOrder(run.steps).flatMap((other) => {
    const warning = other.outputs?.warning;
    const shown = other.id === step.id ? owners.has(step.id) : owners.get(other.id)?.id === step.id;
    return shown && typeof warning === "string" ? [warning] : [];
  });
}

/** What a panel calls one of its steps: "Attempt 2", or a folded step's own stage and attempt, "Checkpoint 3". */
export function panelStepLabel(run: Run, step: Step): string {
  const { label } = (run.manifest ?? []).find(
    (stage) => stage.id === step.stage_id && stage.place === "folded",
  ) ?? { label: "Attempt" };
  return `${label} ${String(step.attempt)}`;
}
