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
  /** The main-path stage it returns to; undefined when it goes further back (`note`) or returns nowhere. */
  returnsTo?: string;
  /** Where it goes when it returns further back: "↺ back to Implement". */
  note?: string;
  /** The stage `note` names: a move there is said by the note, not drawn. */
  notedStage?: string;
}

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
  labels: ReadonlyMap<string, string>,
): AlternativePath {
  if (stage.returns_to && main.has(stage.returns_to))
    return { stage: stage.id, leavesFrom, returnsTo: stage.returns_to };
  const further = stage.loops_to && labels.get(stage.loops_to);
  return {
    stage: stage.id,
    leavesFrom,
    ...(further && { note: `↺ back to ${further}`, notedStage: stage.loops_to ?? "" }),
  };
}

export function shapeOf(
  manifest: readonly Stage[] | null | undefined,
  ran: Iterable<string> = [],
): GraphShape {
  const stages = manifest ?? [];
  const labels = new Map(stages.map((stage) => [stage.id, stage.label]));
  const main = stages.filter((stage) => stage.place === "main_path").map((stage) => stage.id);
  const onMain = new Set(main);
  const alternatives = stages.flatMap((stage) =>
    stage.place === "alternative_path" && stage.leaves_from && onMain.has(stage.leaves_from)
      ? [alternativePath(stage, stage.leaves_from, onMain, labels)]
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
  const unlisted = [...new Set([...labels.keys(), ...ran])].filter(
    (stage) => !placed.has(stage) && !folded.has(stage),
  );
  return { main, alternatives, loops, anyAgentStep, unlisted };
}
