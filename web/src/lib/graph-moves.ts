import type { Schemas } from "@/api/client";
import type { GraphShape } from "@/lib/graph-shape";
import type { GraphNode } from "@/lib/run-graph";

// The run graph's edges (docs/spec/ui-runs.md, Run graph). The main path is always drawn, taken as far as the run went,
// through the stages it passed over. A node off the main path has a stem to the stage it hangs under. A move back is an
// edge only when the run made it, however often; without a run (Insights), when a run of the version did, or as the
// workflow declares it before any run.

type Move = Schemas["StageMove"];

/**
 * `next` along the main path, `stem` from a stage to a node hanging under it, `loop` a failed stage's way back, `back`
 * any other move to an earlier stage, or to or from one the manifest does not list.
 */
export type EdgeRoute = "next" | "stem" | "loop" | "back";

export interface GraphEdge {
  /** `source->target`. */
  id: string;
  /** The two nodes, by id. */
  source: string;
  target: string;
  route: EdgeRoute;
  /** How many times the run went along it; 0 without a run. */
  count: number;
  /** A move back: the nodes that ran again because of it. */
  again: string[];
}

/** The main-path stage each alternative path hangs under. */
export function hostsOf(shape: GraphShape): ReadonlyMap<string, string> {
  return new Map(shape.alternatives.map((path) => [path.stage, path.leavesFrom]));
}

/** Where a stage is along the main path, one under a stage of it as that stage; undefined for any other. */
function placeAlong(shape: GraphShape): (stage: string) => number | undefined {
  const hosts = hostsOf(shape);
  return (stage) => {
    const at = shape.main.indexOf(hosts.get(stage) ?? stage);
    return at < 0 ? undefined : at;
  };
}

/** The stages that ran after each move `source->target`, until the run was back where it left from or went back again. */
function ranAgain(move: Move, shape: GraphShape, ran: readonly string[]): string[] {
  const along = placeAlong(shape);
  const left = along(move.source);
  const again = new Set<string>();
  ran.forEach((stage, at) => {
    if (stage !== move.source || ran[at + 1] !== move.target) return;
    let before = -1;
    for (const later of ran.slice(at + 1)) {
      const place = along(later);
      if (place === undefined || place < before || (left !== undefined && place > left)) return;
      again.add(later);
      before = place;
    }
  });
  return [...again];
}

/** Every move between two stages, in the order first made, with how many times. */
function countMoves(ran: readonly string[]): (Move & { count: number })[] {
  const counted = new Map<string, Move & { count: number }>();
  ran.slice(1).forEach((target, at) => {
    const source = ran[at] ?? target;
    if (source === target) return;
    const id = `${source}->${target}`;
    counted.set(id, { source, target, count: (counted.get(id)?.count ?? 0) + 1 });
  });
  return [...counted.values()];
}

/** The moves a workflow declares back along its main path. */
function declaredBack(shape: GraphShape): Move[] {
  const returns = shape.alternatives.flatMap(({ stage, returnsTo, hiddenUntilStarted }) =>
    returnsTo && !hiddenUntilStarted ? [{ source: stage, target: returnsTo }] : [],
  );
  return [...shape.loops, ...returns];
}

export function edgesOf(
  shape: GraphShape,
  nodes: readonly GraphNode[],
  /** A run's stages in the order its steps began, or the moves the version's runs made. */
  from: { ran: readonly string[] } | { moves: readonly Move[] },
): GraphEdge[] {
  const boxed = new Set(shape.anyAgentStep);
  const along = placeAlong(shape);
  // a run that asked goes on from the stage that asked
  const ran = "ran" in from ? from.ran.filter((stage) => !boxed.has(stage)) : [];
  const known = "ran" in from ? [] : from.moves.length > 0 ? from.moves : declaredBack(shape);
  const made = "ran" in from ? countMoves(ran) : known.map((move) => ({ ...move, count: 0 }));
  const next = shape.main.slice(1).map((target, at): GraphEdge => {
    const source = shape.main[at] ?? "";
    return { id: `${source}->${target}`, source, target, route: "next", count: 0, again: [] };
  });
  const back: GraphEdge[] = [];
  const loops = new Set(shape.loops.map((loop) => `${loop.source}->${loop.target}`));
  for (const { source, target, count } of made) {
    if (boxed.has(source) || boxed.has(target)) continue;
    const start = along(source);
    const end = along(target);
    if (start !== undefined && end !== undefined && end >= start) {
      for (const edge of next.slice(start, end)) edge.count += count;
      continue;
    }
    const id = `${source}->${target}`;
    const again =
      "ran" in from
        ? ranAgain({ source, target }, shape, ran)
        : end !== undefined && start !== undefined
          ? shape.main.slice(end, start + 1)
          : [];
    back.push({ id, source, target, route: loops.has(id) ? "loop" : "back", count, again });
  }
  const stems = nodes.flatMap(({ id, under, attempts }): GraphEdge[] =>
    under === undefined
      ? []
      : [
          {
            id: `${under}->${id}`,
            source: under,
            target: id,
            route: "stem",
            count: attempts.length,
            again: [],
          },
        ],
  );
  return [...next, ...stems, ...back];
}
