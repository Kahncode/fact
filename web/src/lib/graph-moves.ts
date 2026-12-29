import type { Schemas } from "@/api/client";
import type { GraphShape } from "@/lib/graph-shape";
import type { GraphNode } from "@/lib/run-graph";

// The run graph's edges (docs/spec/ui-runs.md, Run graph). The main path is always drawn, taken only where the run went
// from one stage straight to the next. A node off the main path has a stem to the stage it hangs under. A move over
// stages of the main path, or back, is an edge only when the run made it, however often; without a run (Insights), a
// move back when a run of the version did, or as the workflow declares it before any run.

type Move = Schemas["StageMove"];

/**
 * `next` along the main path, `stem` from a stage to a node hanging under it, `jump` a move ahead over
 * stages of the main path, `loop` a failed stage's way back, `back` any other move to an earlier stage, or to or from one
 * the manifest does not list.
 */
export type EdgeRoute = "next" | "stem" | "jump" | "loop" | "back";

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
  /** A stem: the run came back up it, to the stage the node hangs under. */
  returned?: boolean;
}

/** The main-path stage each alternative path hangs under. */
export function hostsOf(shape: GraphShape): ReadonlyMap<string, string> {
  return new Map(shape.alternatives.map((path) => [path.stage, path.leavesFrom]));
}

type Along = (id: string) => number | undefined;

/** Where a node is along the main path, one under a stage of it as that stage; undefined for any other. */
function placeAlong(shape: GraphShape, nodes: readonly GraphNode[]): Along {
  const hosts = new Map([
    ...hostsOf(shape),
    ...nodes.flatMap(({ id, under }) => (under === undefined ? [] : [[id, under] as const])),
  ]);
  return (id) => {
    const at = shape.main.indexOf(hosts.get(id) ?? id);
    return at < 0 ? undefined : at;
  };
}

/** The nodes that ran after each move `source->target`, until the run was back where it left from or went back again. */
function ranAgain(move: Move, along: Along, ran: readonly string[]): string[] {
  const left = along(move.source);
  const again = new Set<string>();
  ran.forEach((node, at) => {
    if (node !== move.source || ran[at + 1] !== move.target) return;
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

/** Every move between two nodes, in the order first made, with how many times. */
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

/** The moves back the version's runs made, and those the workflow declares: all before any run, then of unreached steps. */
function versionBack(shape: GraphShape, moves: readonly Move[], along: Along): Move[] {
  const reached = new Set(moves.map((move) => move.target));
  const returns = shape.alternatives.flatMap(({ stage, returnsTo, hiddenUntilStarted }) =>
    returnsTo && !hiddenUntilStarted && !reached.has(stage)
      ? [{ source: stage, target: returnsTo }]
      : [],
  );
  const made = moves.length > 0 ? moves : shape.loops;
  return [...made, ...returns].filter(({ source, target }) => {
    const [start, end] = [along(source), along(target)];
    return start === undefined || end === undefined || end < start;
  });
}

/** The main path's edges, and the stem of each node hanging under a stage of it. */
function fixedEdges(shape: GraphShape, nodes: readonly GraphNode[]) {
  const edge = (source: string, target: string, route: EdgeRoute, count: number): GraphEdge => ({
    id: `${source}->${target}`,
    source,
    target,
    route,
    count,
    again: [],
  });
  const next = shape.main
    .slice(1)
    .map((target, at) => edge(shape.main[at] ?? "", target, "next", 0));
  const stems = nodes.flatMap(({ id, under, attempts }) =>
    under === undefined ? [] : [edge(under, id, "stem", attempts.length)],
  );
  return { next, stems };
}

export function edgesOf(
  shape: GraphShape,
  nodes: readonly GraphNode[],
  /** A run's nodes in the order its steps began, or the moves the version's runs made. */
  from: { ran: readonly string[] } | { moves: readonly Move[] },
): GraphEdge[] {
  const boxed = new Set(shape.anyAgentStep);
  const along = placeAlong(shape, nodes);
  const { next, stems } = fixedEdges(shape, nodes);
  const loops = new Set(shape.loops.map((loop) => `${loop.source}->${loop.target}`));
  const backRoute = (id: string) => (loops.has(id) ? "loop" : "back");
  if ("moves" in from) {
    const back = versionBack(shape, from.moves, along)
      .filter(({ source, target }) => !boxed.has(source) && !boxed.has(target))
      .map(({ source, target }): GraphEdge => {
        const id = `${source}->${target}`;
        const [start, end] = [along(source), along(target)];
        const again =
          start === undefined || end === undefined ? [] : shape.main.slice(end, start + 1);
        return { id, source, target, route: backRoute(id), count: 0, again };
      });
    return [...next, ...stems, ...back];
  }
  // a run that asked goes on from the stage that asked
  const asking = new Set(nodes.filter((node) => boxed.has(node.stage)).map((node) => node.id));
  const ran = from.ran.filter((id) => !asking.has(id));
  const stemOf = new Map(stems.map((stem) => [stem.target, stem]));
  const others: GraphEdge[] = [];
  for (const { source, target, count } of countMoves(ran)) {
    if (stemOf.has(target)) continue; // its stem is the way to it
    const stem = stemOf.get(source);
    if (stem?.source === target) {
      stem.returned = true;
      continue;
    }
    const id = `${source}->${target}`;
    const [start, end] = [along(source), along(target)];
    const ahead = start !== undefined && end !== undefined && end > start;
    const straight = ahead && end === start + 1 ? next[start] : undefined;
    if (straight) straight.count += count;
    else if (ahead) others.push({ id, source, target, route: "jump", count, again: [] });
    else {
      const again = ranAgain({ source, target }, along, ran);
      others.push({ id, source, target, route: backRoute(id), count, again });
    }
  }
  return [...next, ...stems, ...others];
}
