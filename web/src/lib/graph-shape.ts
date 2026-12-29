import type { Schemas } from "@/api/client";

// The shape of a workflow's graph (docs/spec/ui-runs.md, Run graph), as its stage manifest declares it: the main path in
// order, the alternative paths off it, the failure loops back along it, and the stages any agent step can lead to. It
// says nothing of a run, so the same workflow version always has the same one. A folded stage is in none of it: its steps
// belong to the step they follow (`@/lib/folded-steps`), unless a run ended on one, which `ran` then names.

type Stage = Schemas["ManifestStage"];

export interface AlternativePath {
  stage: string;
  /** The main-path stage it hangs under. */
  leavesFrom: string;
  /** The main-path stage it goes back to; undefined when that is none. */
  returnsTo?: string;
  /** It shows only where it ran (`hidden_until_started`). */
  hiddenUntilStarted?: boolean;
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
  /** Stages with no place in the workflow: those a run ran that its manifest does not list, or the folded one it ended on. */
  unlisted: string[];
}

function alternativePath(
  stage: Stage,
  leavesFrom: string,
  main: ReadonlySet<string>,
): AlternativePath {
  const hidden = stage.hidden_until_started;
  // a hidden one's failure loop is no way back it is known for: it names one in `returns_to` alone
  const back = hidden ? [stage.returns_to] : [stage.returns_to, stage.loops_to];
  const returnsTo = back.find((id) => id && main.has(id));
  return {
    stage: stage.id,
    leavesFrom,
    ...(returnsTo && { returnsTo }),
    ...(hidden && { hiddenUntilStarted: true }),
  };
}

export function shapeOf(
  manifest: readonly Stage[] | null | undefined,
  ran: Iterable<string> = [],
): GraphShape {
  const stages = manifest ?? [];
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
  const declared = stages.filter((stage) => stage.place !== "folded").map((stage) => stage.id);
  const unlisted = [...new Set([...declared, ...ran])].filter((stage) => !placed.has(stage));
  return { main, alternatives, loops, anyAgentStep, unlisted };
}
