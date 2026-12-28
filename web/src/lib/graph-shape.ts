import type { Schemas } from "@/api/client";

// The shape of a workflow's graph (docs/spec/ui-runs.md, Run graph), as its stage manifest declares it: the main path in
// order, the alternative paths off it, the failure loops back along it, and the stages any agent step can lead to. It
// says nothing of a run, so the same workflow version always has the same one. A folded stage (the framework's
// checkpoint) is in none of it: its steps belong to the step they follow (`@/lib/folded-steps`).

type Stage = Schemas["ManifestStage"];

export interface AlternativePath {
  stage: string;
  /** The main-path stage it hangs under. */
  leavesFrom: string;
  /** The main-path stage it goes back to; undefined when that is none. */
  returnsTo?: string;
  /** It shows only where it ran: nothing a person planned, and most runs never need it. */
  onceRan?: boolean;
}

/** The framework's check of a changed `.fact/`, which it adds to every `Checks` step's stages. */
const FACT_CHECK = "fact_check";

export interface Loop {
  source: string;
  target: string;
}

export interface GraphShape {
  main: string[];
  alternatives: AlternativePath[];
  loops: Loop[];
  anyAgentStep: string[];
  /** Stages with no place in the workflow: those a run ran that its manifest does not list. */
  unlisted: string[];
}

function alternativePath(
  stage: Stage,
  leavesFrom: string,
  main: ReadonlySet<string>,
): AlternativePath {
  if (stage.id === FACT_CHECK) return { stage: stage.id, leavesFrom, onceRan: true };
  const returnsTo = [stage.returns_to, stage.loops_to].find((id) => id && main.has(id));
  return { stage: stage.id, leavesFrom, ...(returnsTo && { returnsTo }) };
}

/** The manifest with the `.fact/` check off the main path, under the check before it. */
function withoutFactCheck(manifest: readonly Stage[]): Stage[] {
  const at = manifest.findIndex((stage) => stage.id === FACT_CHECK);
  const before = manifest.slice(0, Math.max(0, at)).findLast((s) => s.place === "main_path")?.id;
  if (before === undefined) return [...manifest];
  return manifest.map((stage) => {
    if (stage.id === FACT_CHECK)
      return { ...stage, place: "alternative_path", leaves_from: before };
    return stage.leaves_from === FACT_CHECK ? { ...stage, leaves_from: before } : stage;
  });
}

export function shapeOf(
  manifest: readonly Stage[] | null | undefined,
  ran: Iterable<string> = [],
): GraphShape {
  const stages = withoutFactCheck(manifest ?? []);
  const main = stages.filter((stage) => stage.place === "main_path").map((stage) => stage.id);
  const onMain = new Set(main);
  const alternatives = stages.flatMap((stage) =>
    stage.place === "alternative_path" && stage.leaves_from && onMain.has(stage.leaves_from)
      ? [alternativePath(stage, stage.leaves_from, onMain)]
      : [],
  );
  const leaves = new Map(alternatives.map((path) => [path.stage, path.leavesFrom]));
  // a stage failing into its own alternative path (Wait for CI, into Fix CI) is that path's edge, not a loop
  const loops = stages.flatMap((stage) =>
    onMain.has(stage.id) &&
    stage.loops_to &&
    (onMain.has(stage.loops_to) || leaves.has(stage.loops_to)) &&
    leaves.get(stage.loops_to) !== stage.id
      ? [{ source: stage.id, target: stage.loops_to }]
      : [],
  );
  const anyAgentStep = stages
    .filter((stage) => stage.place === "any_agent_step")
    .map((stage) => stage.id);
  const placed = new Set([...main, ...leaves.keys(), ...anyAgentStep]);
  const folded = new Set(
    stages.filter((stage) => stage.place === "folded").map((stage) => stage.id),
  );
  const unlisted = [...new Set([...stages.map((stage) => stage.id), ...ran])].filter(
    (stage) => !placed.has(stage) && !folded.has(stage),
  );
  return { main, alternatives, loops, anyAgentStep, unlisted };
}
