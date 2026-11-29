import type { Schemas } from "@/api/client";
import { timelineRows } from "@/lib/timeline";

// The run graph's model (docs/spec/11-ui-and-notifications.md, Run graph): one node per stage in the manifest's order,
// a forward edge between consecutive stages, and a back edge for each stage's `loops_to`. A run's steps give each node
// its status, total duration and attempt count; without them (Insights) the nodes carry no status.

type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

export type NodeStatus = "not_started" | "running" | "passed" | "failed" | "skipped" | "waiting";

export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  not_started: "Not started",
  running: "Running",
  passed: "Passed",
  failed: "Failed",
  skipped: "Skipped",
  waiting: "Waiting on you",
};

/** Each status's node style; the dot uses the status colour, the border tells running and waiting apart at a glance. */
export const NODE_STYLES: Record<NodeStatus, string> = {
  not_started: "border-dashed border-status-queued",
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
  skipped: "border-dashed border-status-queued opacity-60",
  waiting: "border-status-waiting",
};

export const NODE_DOTS: Record<NodeStatus, string> = {
  not_started: "bg-status-queued",
  running: "bg-status-running",
  passed: "bg-status-passed",
  failed: "bg-status-failed",
  skipped: "bg-status-queued",
  waiting: "bg-status-waiting",
};

export interface GraphNode {
  stage: string;
  label: string;
  /** Undefined when drawn without a run. */
  status?: NodeStatus;
  attempts: Step[]; // in attempt order
  seconds: number | null; // every attempt's duration added up; null before the first starts
}

export interface GraphEdge {
  source: string;
  target: string;
  loop: boolean;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** A stage's status from its latest attempt; a stage that never ran is skipped once a later stage ran or the run ended. */
export function nodeStatus(attempts: readonly Step[], passedOver: boolean): NodeStatus {
  const latest = attempts.at(-1);
  if (!latest) return passedOver ? "skipped" : "not_started";
  if (latest.status === "queued") return "not_started";
  if (latest.status === "running") return "running";
  if (
    latest.status === "waiting" ||
    latest.outcome === "needs_human" ||
    latest.outcome === "rate_limited"
  ) {
    return "waiting";
  }
  if (latest.outcome === "passed") return "passed";
  if (latest.outcome === "stopped") return "skipped";
  return "failed";
}

function secondsOf(attempts: readonly Step[], now: Date): number | null {
  const started = attempts.filter((step) => step.started_at);
  if (started.length === 0) return null;
  return started.reduce((sum, step) => {
    const end = step.ended_at ? Date.parse(step.ended_at) : now.getTime();
    return sum + Math.max(0, end - Date.parse(step.started_at ?? "")) / 1000;
  }, 0);
}

/** Lay out the graph; `run` is undefined to draw the manifest alone. */
export function buildGraph(
  manifest: readonly Stage[] | null | undefined,
  run: { steps: readonly Step[]; finished: boolean } | undefined,
  now: Date,
): Graph {
  const steps = run?.steps ?? [];
  const rows = timelineRows(manifest, steps);
  const attemptsOf = rows.map((row) =>
    steps.filter((step) => step.stage_id === row.stage).sort((a, b) => a.attempt - b.attempt),
  );
  const lastRan = attemptsOf.findLastIndex((attempts) => attempts.length > 0);
  const nodes = rows.map((row, index): GraphNode => {
    const attempts = attemptsOf[index] ?? [];
    const node: GraphNode = {
      stage: row.stage,
      label: row.label,
      attempts,
      seconds: secondsOf(attempts, now),
    };
    if (run) node.status = nodeStatus(attempts, run.finished || index < lastRan);
    return node;
  });
  const edges: GraphEdge[] = rows.slice(1).map((row, index) => ({
    source: rows[index]?.stage ?? "",
    target: row.stage,
    loop: false,
  }));
  const ids = new Set(rows.map((row) => row.stage));
  for (const stage of manifest ?? []) {
    if (stage.loops_to && ids.has(stage.loops_to)) {
      edges.push({ source: stage.id, target: stage.loops_to, loop: true });
    }
  }
  return { nodes, edges };
}
