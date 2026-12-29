import type { Schemas } from "@/api/client";
import { attemptsOf, inOrder, stageLabels, stepLabel } from "@/lib/step-order";

// The steps of a folded stage (docs/spec/ui-runs.md, Run graph): a stage its workflow declares folded, as the framework
// does its pushes, is no stage of any view: not of the graph, the steps table or Insights. Its step belongs to the one it
// follows, the last one begun before it: its warnings show on that step, and in that step's panel it has a tab only when
// it warned or did not pass. The one that ended the run by not passing is a step of its own, so a person sees where the
// run stopped.

type Run = Pick<Schemas["RunDetail"], "steps" | "manifest" | "end">;
type Step = Schemas["StepOut"];

/** The ids of the stages no view shows. */
export function foldedStages(manifest: Run["manifest"] | undefined): ReadonlySet<string> {
  const folded = (manifest ?? []).filter((stage) => stage.place === "folded");
  return new Set(folded.map((stage) => stage.id));
}

function didNotPass(step: Step): boolean {
  return step.outcome !== null && step.outcome !== "passed";
}

function warned(step: Step): boolean {
  return typeof step.outputs?.warning === "string";
}

/**
 * Whether `step`, a folded one, ended the run by not passing: the run's `end` names it. A run ended any other way has
 * none, however its folded steps went: it went on past them.
 */
function endedRun({ end }: Run, step: Step): boolean {
  if (!end || end.cause === "code_error") return false; // the workflow's code failed there, not the step
  return step.stage_id === end.stage && step.attempt === end.attempt && didNotPass(step);
}

/** Says of a step of the run whether it is folded. */
function foldedIn(run: Run): (step: Step) => boolean {
  const folded = foldedStages(run.manifest);
  return (step) => folded.has(step.stage_id) && !endedRun(run, step);
}

/** The run's steps a person is shown: all but the folded ones. */
export function shownSteps(run: Run): Step[] {
  const isFolded = foldedIn(run);
  return run.steps.filter((step) => !isFolded(step));
}

/** Whether a folded step has something to say. */
function hasTrouble(step: Step): boolean {
  return didNotPass(step) || warned(step);
}

/** Each folded step's id, with the step it follows; one that follows none is left out. */
export function foldedInto(run: Run): ReadonlyMap<string, Step> {
  const isFolded = foldedIn(run);
  const owners = new Map<string, Step>();
  let owner: Step | undefined;
  for (const step of inOrder(run.steps)) {
    if (!isFolded(step)) owner = step;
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
  return attemptsOf(run, owner)
    .filter((attempt) => !owners.has(attempt.id)) // a folded stage's earlier ones are other steps'
    .flatMap((attempt) => [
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
  const folded = ownerOf(run, step) !== step;
  return `${folded ? stepLabel(step, stageLabels(run)) : "Attempt"} ${String(step.attempt)}`;
}
