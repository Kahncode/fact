import type { Schemas } from "@/api/client";
import { hostsOf } from "@/lib/graph-moves";
import type { GraphShape } from "@/lib/graph-shape";
import type { GraphNode } from "@/lib/run-graph";

// Which nodes the run graph has (docs/spec/ui-runs.md, Run graph): the main path, what hangs under it, then the stages no
// manifest lists. A stage off the main path hangs where the workflow declares it, and in a run also under each other
// stage it ran after, with the attempts made there.

type Step = Schemas["StepOut"];
type Move = Schemas["StageMove"];

/** Where a node stands and which attempts are its own. */
export type Place = Pick<GraphNode, "id" | "stage" | "under" | "backTo" | "attempts">;

const own = (stage: string, attempts: Step[] = []): Place => ({ id: stage, stage, attempts });

/** The declared place of each alternative path. */
function declaredPlaces(shape: GraphShape): Place[] {
  return shape.alternatives.map(({ stage, leavesFrom, returnsTo }) => ({
    ...own(stage),
    under: leavesFrom,
    ...(returnsTo && returnsTo !== leavesFrom && { backTo: returnsTo }),
  }));
}

const hiddenIn = (shape: GraphShape) =>
  new Set(shape.alternatives.filter((path) => path.hiddenUntilStarted).map((path) => path.stage));

/** A run's places, from its steps in the order they began. */
export function runPlaces(shape: GraphShape, steps: readonly Step[]): Place[] {
  const declared = new Map(declaredPlaces(shape).map((place) => [place.stage, place]));
  const asking = new Set(shape.anyAgentStep);
  const found = new Map<string, Place>();
  const attempts = new Map<string, Step[]>();
  let host: string | undefined; // the last stage begun that hangs under no other
  for (const step of steps) {
    const stage = step.stage_id;
    const home = declared.get(stage);
    if (!home && !asking.has(stage)) {
      host = stage;
      attempts.set(stage, [...(attempts.get(stage) ?? []), step]);
      continue;
    }
    const under = host ?? home?.under ?? shape.main[0];
    if (home && under === home.under) {
      home.attempts.push(step);
    } else if (under !== undefined) {
      const id = `${stage}@${under}`;
      const place = found.get(id) ?? { id, stage, under, attempts: [] };
      place.attempts.push(step);
      found.set(id, place);
    }
  }
  const hidden = hiddenIn(shape);
  return [
    ...shape.main.map((stage) => own(stage, attempts.get(stage))),
    ...[...declared.values()].filter((p) => p.attempts.length > 0 || !hidden.has(p.stage)),
    ...found.values(),
    ...shape.unlisted.map((stage) => own(stage, attempts.get(stage))),
  ];
}

/** A version's places: all it declares, and a stage that asks a person under each stage whose runs asked. */
export function versionPlaces(shape: GraphShape, moves: readonly Move[]): Place[] {
  const reached = new Set(moves.map((move) => move.target));
  const hidden = hiddenIn(shape);
  const hosts = hostsOf(shape);
  const asking = new Set(shape.anyAgentStep);
  const asked = new Map<string, Place>();
  for (const { source, target } of moves) {
    if (!asking.has(target) || asking.has(source)) continue;
    const under = hosts.get(source) ?? source;
    asked.set(`${target}@${under}`, { ...own(target), id: `${target}@${under}`, under });
  }
  return [
    ...shape.main.map((stage) => own(stage)),
    ...declaredPlaces(shape).filter(({ stage }) => !hidden.has(stage) || reached.has(stage)),
    ...asked.values(),
    ...shape.unlisted.map((stage) => own(stage)),
  ];
}

/** The nodes a run went through, by id, in the order its steps began. */
export function nodesRan(places: readonly Place[], steps: readonly Step[]): string[] {
  const nodes = new Map(places.flatMap(({ id, attempts }) => attempts.map((s) => [s.id, id])));
  return steps.flatMap((step) => nodes.get(step.id) ?? []);
}
