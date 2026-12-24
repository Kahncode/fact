import type { Schemas } from "@/api/client";
import { apiDate, elapsedSeconds } from "@/lib/format";
import type { Status } from "@/lib/status";

// The run graph's model (docs/spec/ui-runs.md, Run graph): one node per stage in the manifest's order
// (then any stage a step ran that the manifest does not list), a forward edge between consecutive stages, an edge for
// each stage's `loops_to`, and an edge for each move the run made between two stages the others do not cover (a stage
// skipped, a gate asked midway). An edge the run took is `taken`; one going back in the stages' order is `back`. A
// run's steps give each node its status, total duration and attempt count; without them (Insights) nodes carry no
// status. `cursor` is where the run is: the stage running or waiting, else the one that ran last.

type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

export type NodeStatus = "not_started" | "running" | "passed" | "failed" | "skipped" | "waiting";

export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  not_started: "Not started",
  running: "Running",
  passed: "Passed",
  failed: "Failed",
  skipped: "Skipped",
  waiting: "Waiting for you",
};

/** Each status's node style; the dot uses the status color, the border tells running and waiting apart at a glance. */
export const NODE_STYLES: Record<NodeStatus, string> = {
  not_started: "border-dashed border-status-queued",
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
  skipped: "border-dashed border-status-queued opacity-60",
  waiting: "border-status-waiting",
};

/** The status a node's dot shows. */
export const NODE_DOTS: Record<NodeStatus, Status> = {
  not_started: "queued",
  running: "running",
  passed: "passed",
  failed: "failed",
  skipped: "queued",
  waiting: "waiting",
};

export interface GraphNode {
  stage: string;
  label: string;
  executor: string;
  /** Undefined when drawn without a run. */
  status?: NodeStatus;
  attempts: Step[]; // in attempt order
  seconds: number | null; // every attempt's duration added up; null before the first starts
  /** What a limit did to the stage: "reached its 60 min limit, resumed (2 of 4)", or why it ended there. */
  limitNote?: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  /** A stage's `loops_to`. */
  loop: boolean;
  /** It goes back in the stages' order (a loop, or a move back): drawn around the row, not through the layout. */
  back: boolean;
  /** The run moved along it. */
  taken: boolean;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** The stage the view centers on and follows; undefined without a node. */
  cursor: string | undefined;
}

interface Row {
  stage: string;
  label: string;
  executor: string;
}

/** The manifest's stages in order, then any stage a step ran that the manifest does not list, in order of its steps. */
export function stageRows(
  manifest: readonly Stage[] | null | undefined,
  steps: readonly Step[],
): Row[] {
  const rows: Row[] = (manifest ?? []).map((stage) => ({
    stage: stage.id,
    label: stage.label,
    executor: stage.executor,
  }));
  for (const step of steps) {
    if (!rows.some((row) => row.stage === step.stage_id)) {
      rows.push({
        stage: step.stage_id,
        label: step.name ?? step.stage_id,
        executor: step.executor,
      });
    }
  }
  return rows;
}

/** A stage's status from its latest attempt; a stage that never ran is skipped once a later stage ran or the run ended. */
export function nodeStatus(attempts: readonly Step[], passedOver: boolean): NodeStatus {
  const latest = attempts.at(-1);
  if (!latest) return passedOver ? "skipped" : "not_started";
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

/** The steps in the order they began. */
export function chronological(steps: readonly Step[]): Step[] {
  const at = (step: Step) => {
    const when = step.started_at ?? step.queued_at;
    return when ? apiDate(when).getTime() : Infinity;
  };
  return [...steps].sort((a, b) => at(a) - at(b));
}

/** Each move between two stages, in order (`a->b`). */
function moves(steps: readonly Step[]): string[] {
  const order = chronological(steps).map((step) => step.stage_id);
  return order.slice(1).flatMap((stage, index) => {
    const from = order[index];
    return from !== undefined && from !== stage ? [`${from}->${stage}`] : [];
  });
}

function edgesOf(
  rows: readonly Row[],
  manifest: readonly Stage[],
  steps: readonly Step[],
): GraphEdge[] {
  const index = new Map(rows.map((row, at) => [row.stage, at]));
  const taken = new Set(moves(steps));
  const edges = new Map<string, GraphEdge>();
  const add = (source: string, target: string, loop: boolean) => {
    const key = `${source}->${target}`;
    if (edges.has(key)) return;
    const back = (index.get(target) ?? 0) <= (index.get(source) ?? 0);
    edges.set(key, { source, target, loop, back, taken: taken.has(key) });
  };
  rows.slice(1).forEach((row, at) => {
    add(rows[at]?.stage ?? "", row.stage, false);
  });
  for (const stage of manifest) {
    if (stage.loops_to && index.has(stage.loops_to)) add(stage.id, stage.loops_to, true);
  }
  for (const move of taken) {
    const [source = "", target = ""] = move.split("->");
    if (index.has(source) && index.has(target)) add(source, target, false);
  }
  return [...edges.values()];
}

/** The stage running or waiting, else the one whose attempt began last, else the first. */
function cursorOf(nodes: readonly GraphNode[], steps: readonly Step[]): string | undefined {
  const active = nodes.find((node) => node.status === "running" || node.status === "waiting");
  return active?.stage ?? chronological(steps).at(-1)?.stage_id ?? nodes[0]?.stage;
}

/** Build the graph; `run` is undefined to draw the manifest alone. */
export function buildGraph(
  manifest: readonly Stage[] | null | undefined,
  run: { steps: readonly Step[]; finished: boolean } | undefined,
  now: Date,
): Graph {
  const steps = run?.steps ?? [];
  const rows = stageRows(manifest, steps);
  const attemptsOf = rows.map((row) =>
    steps.filter((step) => step.stage_id === row.stage).sort((a, b) => a.attempt - b.attempt),
  );
  const lastRan = attemptsOf.findLastIndex((attempts) => attempts.length > 0);
  const nodes = rows.map((row, index): GraphNode => {
    const attempts = attemptsOf[index] ?? [];
    const node: GraphNode = { ...row, attempts, seconds: secondsOf(attempts, now) };
    if (run) node.status = nodeStatus(attempts, run.finished || index < lastRan);
    const note = limitNote(attempts);
    if (note !== undefined) node.limitNote = note;
    return node;
  });
  return { nodes, edges: edgesOf(rows, manifest ?? [], steps), cursor: cursorOf(nodes, steps) };
}
