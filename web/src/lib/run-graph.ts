import type { Schemas } from "@/api/client";
import { foldedInto, foldedStages, foldedWarnings } from "@/lib/folded-steps";
import { elapsedSeconds } from "@/lib/format";
import { shapeOf, type GraphShape } from "@/lib/graph-shape";
import type { Status } from "@/lib/status";
import { inOrder } from "@/lib/step-order";

// The run graph's model (docs/spec/ui-runs.md, Run graph): the workflow's shape (`@/lib/graph-shape`) with one node per
// stage, an edge for each move the shape declares, and the edge into the "From any agent step" box from each stage that
// asked. A run's steps give each node its status, total duration and attempt count, and mark the edges it took; without
// them (Insights) nodes carry no status. A move the version's runs made that the shape does not declare (`moves`) draws
// an edge too; the one the run shown made itself draws none until the page reads the moves again. `cursor` is
// where the run is: the stage running or waiting, else the one that ran last.

type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];
type Move = Schemas["StageMove"];

/** `skipped`: a main-path stage the run passed over. `not_needed`: a path off it that nothing called for. */
export type NodeStatus =
  "not_started" | "running" | "passed" | "failed" | "skipped" | "not_needed" | "waiting";

export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  not_started: "Not started",
  running: "Running",
  passed: "Passed",
  failed: "Failed",
  skipped: "Skipped",
  not_needed: "Not needed",
  waiting: "Waiting for you",
};

/** Each status's node style; the dot uses the status color, the border tells running and waiting apart at a glance. */
export const NODE_STYLES: Record<NodeStatus, string> = {
  not_started: "border-dashed border-status-queued",
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
  skipped: "border-dashed border-status-queued opacity-60",
  not_needed: "border-dashed border-status-queued opacity-60",
  waiting: "border-status-waiting",
};

/** The status a node's dot shows. */
export const NODE_DOTS: Record<NodeStatus, Status> = {
  not_started: "queued",
  running: "running",
  passed: "passed",
  failed: "failed",
  skipped: "queued",
  not_needed: "queued",
  waiting: "waiting",
};

export interface GraphNode {
  stage: string;
  label: string;
  /** Undefined for a stage the manifest does not name and that never ran. */
  executor: Schemas["StepExecutor"] | undefined;
  /** Undefined when drawn without a run. */
  status?: NodeStatus;
  attempts: Step[]; // in attempt order
  seconds: number | null; // every attempt's duration added up; null before the first starts
  /** What a limit did to the stage: "reached its 60 min limit, resumed (2 of 4)", or why it ended there. */
  limitNote?: string;
  /** What the checkpoints of its latest attempt warned of. */
  warnings: string[];
}

/**
 * How an edge is routed: `next` along the main path, `leave` and `return` between a stage and an alternative path under
 * it, `loop` a failure's way back, `ask` into the box any agent step can lead to, `answer` between its stages, `move`
 * one that only runs know.
 */
export type EdgeRoute = "next" | "leave" | "return" | "loop" | "ask" | "answer" | "move";

export interface GraphEdge {
  source: string;
  target: string;
  route: EdgeRoute;
  /** The run moved along it. */
  taken: boolean;
}

export interface Graph {
  shape: GraphShape;
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** The stage the view centers on and follows; undefined without a node. */
  cursor: string | undefined;
}

/** A stage's status from its latest attempt; `unrun` is what one that never ran is. */
export function nodeStatus(attempts: readonly Step[], unrun: NodeStatus): NodeStatus {
  const latest = attempts.at(-1);
  if (!latest) return unrun;
  if (latest.status === "queued") return "not_started";
  if (latest.status === "running") return "running";
  if (latest.status === "waiting" || latest.outcome === "needs_human") return "waiting";
  if (latest.outcome === "passed") return "passed";
  if (latest.outcome === "stopped") return "skipped";
  return "failed";
}

/** The note of the limit that stopped an attempt (`outputs.limit`, `fact.core.step_limits`). */
function noteOf(step: Step | undefined): string | undefined {
  const limit = step?.outputs?.limit as { note?: unknown } | undefined;
  return typeof limit?.note === "string" ? limit.note : undefined;
}

/** What the node says of a limit: the latest attempt's; while that one goes, the previous one's. */
export function limitNote(attempts: readonly Step[]): string | undefined {
  const latest = attempts.at(-1);
  return noteOf(latest) ?? (latest?.ended_at === null ? noteOf(attempts.at(-2)) : undefined);
}

function secondsOf(attempts: readonly Step[], now: Date): number | null {
  const ran = attempts.map((step) => elapsedSeconds(step.started_at, step.ended_at, now));
  const known = ran.filter((seconds) => seconds !== null);
  return known.length === 0 ? null : known.reduce((sum, seconds) => sum + seconds, 0);
}

/** The moves the run made between two stages, `ran` its stages in the order its steps began. */
function movesOf(ran: readonly string[]): Set<string> {
  return new Set(
    ran.slice(1).flatMap((stage, at) => (ran[at] === stage ? [] : [`${ran[at] ?? ""}->${stage}`])),
  );
}

function edgesOf(
  shape: GraphShape,
  ran: readonly string[],
  versionMoves: readonly Move[],
): GraphEdge[] {
  // a run that asked goes on from the stage that asked: the box draws no edge out of it
  const outsideBox = ran.filter((stage) => !shape.anyAgentStep.includes(stage));
  const moves = new Set([...movesOf(ran), ...movesOf(outsideBox)]);
  const edges = new Map<string, GraphEdge>();
  const add = (source: string, target: string, route: EdgeRoute) => {
    const key = `${source}->${target}`;
    if (!edges.has(key)) edges.set(key, { source, target, route, taken: moves.has(key) });
  };
  const chain = (stages: readonly string[], route: EdgeRoute) => {
    stages.slice(1).forEach((stage, at) => {
      add(stages[at] ?? "", stage, route);
    });
  };
  chain(shape.main, "next");
  for (const path of shape.alternatives) {
    add(path.leavesFrom, path.stage, "leave");
    if (path.returnsTo) add(path.stage, path.returnsTo, "return");
  }
  for (const loop of shape.loops) add(loop.source, loop.target, "loop");
  chain(shape.anyAgentStep, "answer");
  // last, so the lanes they take in a gutter move no other edge once the run asks
  const askers = [...shape.main, ...shape.alternatives.map((path) => path.stage)];
  for (const target of shape.anyAgentStep)
    for (const source of askers) if (moves.has(`${source}->${target}`)) add(source, target, "ask");
  const boxed = new Set(shape.anyAgentStep);
  const noted = new Map(shape.alternatives.map((path) => [path.stage, path.notedStage]));
  for (const { source, target } of versionMoves) {
    if ((boxed.has(source) && !boxed.has(target)) || noted.get(source) === target) continue;
    add(source, target, boxed.has(target) && !boxed.has(source) ? "ask" : "move");
  }
  return [...edges.values()];
}

/**
 * What a stage that never ran is: once the run ended, or passed it over (a later main-path stage ran), skipped on the
 * main path and not needed off it. An alternative path is not needed once the stage it leaves from passed and the run
 * went on along the main path, or was itself passed over.
 */
function unrunStatus(
  stage: string,
  shape: GraphShape,
  ran: readonly string[],
  passed: (stage: string) => boolean,
  finished: boolean,
): NodeStatus {
  const lastRan = shape.main.findLastIndex((other) => ran.includes(other));
  const at = shape.main.indexOf(stage);
  if (at >= 0) return finished || at < lastRan ? "skipped" : "not_started";
  if (finished) return "not_needed";
  const from = shape.alternatives.find((path) => path.stage === stage)?.leavesFrom;
  if (from === undefined) return "not_started";
  const left = ran.lastIndexOf(from);
  if (left < 0) return shape.main.indexOf(from) < lastRan ? "not_needed" : "not_started";
  const wentOn = ran.slice(left + 1).some((other) => shape.main.includes(other));
  return passed(from) && wentOn ? "not_needed" : "not_started";
}

/** The stage running or waiting, else the one whose attempt began last, else the first. */
function cursorOf(nodes: readonly GraphNode[], ran: readonly string[]): string | undefined {
  const active = nodes.find((node) => node.status === "running" || node.status === "waiting");
  return active?.stage ?? ran.at(-1) ?? nodes[0]?.stage;
}

/** Build the graph; `run` is undefined to draw the manifest alone. */
export function buildGraph(
  manifest: readonly Stage[] | null | undefined,
  run: { steps: Step[]; finished: boolean } | undefined,
  now: Date,
  moves: readonly Move[] = [],
): Graph {
  const recorded = { steps: run?.steps ?? [], manifest: manifest ? [...manifest] : null };
  const folded = foldedStages(recorded.manifest);
  const owners = foldedInto(recorded);
  const steps = inOrder(recorded.steps).filter((step) => !folded.has(step.stage_id));
  const ran = steps.map((step) => step.stage_id);
  // a stage only a move names (a project's own code ran it) has its node from the start, ahead of the run's own, so the
  // run going on moves no node
  const shape = shapeOf(manifest, [...moves.flatMap((move) => [move.source, move.target]), ...ran]);
  const attemptsOf = (stage: string) =>
    steps.filter((step) => step.stage_id === stage).sort((a, b) => a.attempt - b.attempt);
  const passed = (stage: string) => attemptsOf(stage).at(-1)?.outcome === "passed";
  const inShape = [
    ...shape.main,
    ...shape.alternatives.map((path) => path.stage),
    ...shape.anyAgentStep,
    ...shape.unlisted,
  ];
  const nodes = inShape.map((stage): GraphNode => {
    const declared = manifest?.find((other) => other.id === stage);
    const attempts = attemptsOf(stage);
    const latest = attempts.at(-1);
    const node: GraphNode = {
      stage,
      label: declared?.label ?? latest?.name ?? stage,
      executor: declared?.executor ?? latest?.executor,
      attempts,
      seconds: secondsOf(attempts, now),
      warnings: latest ? foldedWarnings(recorded, latest, owners) : [],
    };
    if (run)
      node.status = nodeStatus(attempts, unrunStatus(stage, shape, ran, passed, run.finished));
    const note = limitNote(attempts);
    if (note !== undefined) node.limitNote = note;
    return node;
  });
  return { shape, nodes, edges: edgesOf(shape, ran, moves), cursor: cursorOf(nodes, ran) };
}
