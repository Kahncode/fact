import type { Schemas } from "@/api/client";
import { foldedInto, foldedWarnings, shownSteps } from "@/lib/folded-steps";
import { elapsedSeconds } from "@/lib/format";
import { edgesOf, type GraphEdge } from "@/lib/graph-moves";
import { nodesRan, runPlaces, versionPlaces } from "@/lib/graph-places";
import { shapeOf, type GraphShape } from "@/lib/graph-shape";
import { finishedStep, isPausedStep, type StepReading, type StepRun } from "@/lib/run-status";
import type { Status } from "@/lib/status";
import { inOrder } from "@/lib/step-order";

// The run graph's model (docs/spec/ui-runs.md, Run graph): the workflow's shape (`@/lib/graph-shape`) with one node per
// stage, those off the main path hanging under a stage of it, and the moves between them (`@/lib/graph-moves`). A run's
// steps give each node its status, total duration and attempt count; without them (Insights) nodes carry no status, and
// the nodes off the main path are those the version's runs reached (`moves`). `cursor` is where the run is: the node
// running, waiting or paused, else the one that ran last.

type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];
type Move = Schemas["StageMove"];

/** `skipped`: a main-path stage the run passed over. `not_needed`: a path off it that nothing called for. */
export type NodeStatus =
  StepReading | "not_started" | "running" | "skipped" | "not_needed" | "paused";

export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  not_started: "Not started",
  running: "Running",
  passed: "Passed",
  failed: "Failed",
  skipped: "Skipped",
  not_needed: "Not needed",
  waiting: "Waiting for you",
  not_approved: "Not approved",
  stopped: "Stopped",
  paused: "Paused",
};

const NOT_TAKEN = "border-dashed border-status-queued text-muted-foreground";

/** Each status's border, a node's and a chip's: its color once the step began, dashed grey while the run has not taken it. */
export const NODE_STYLES: Record<NodeStatus, string> = {
  not_started: NOT_TAKEN,
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
  skipped: NOT_TAKEN,
  not_needed: NOT_TAKEN,
  waiting: "border-status-waiting",
  not_approved: "border-status-queued",
  stopped: "border-status-queued",
  paused: "border-status-queued",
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
  not_approved: "queued",
  stopped: "queued",
  paused: "paused",
};

export interface GraphNode {
  /** Its stage; `<stage>@<under>` for a stage any agent step can lead to, or one that ran off another stage than declared. */
  id: string;
  stage: string;
  /** Off the main path: the stage it hangs under. */
  under?: string;
  /** The stage it goes back to, when that is another than the one it hangs under. */
  backTo?: string;
  label: string;
  /** What the step does, when the workflow says. */
  description?: string;
  /** Undefined for a stage the manifest does not name and that never ran. */
  executor: Schemas["StepExecutor"] | undefined;
  /** Undefined when drawn without a run. */
  status?: NodeStatus;
  attempts: Step[]; // in attempt order
  seconds: number | null; // every attempt's duration added up; null before the first starts
  /** What a limit did to the stage: "reached the 60 min limit, resumed (2 of 4)", or why it ended there. */
  limitNote?: string;
  /** What the steps folded into its latest attempt warned of. */
  warnings: string[];
}

export interface Graph {
  shape: GraphShape;
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** The node the view centers on and follows, by id; undefined without a node. */
  cursor: string | undefined;
}

/** A stage's status from its latest attempt; `unrun` is what one that never ran is. */
export function nodeStatus(
  attempts: readonly Step[],
  unrun: NodeStatus,
  run: Pick<StepRun, "outcome" | "end">,
): NodeStatus {
  const latest = attempts.at(-1);
  if (!latest) return unrun;
  if (latest.status === "queued") return "not_started";
  if (latest.status === "running") return "running";
  if (latest.status === "waiting") return "waiting";
  const { outcome } = latest;
  return outcome ? finishedStep({ ...latest, outcome }, run).reading : "failed";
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

const ACTIVE: readonly NodeStatus[] = ["running", "waiting", "paused"];

/** The node running, waiting or paused, else the one whose attempt began last, else the first. */
function cursorOf(nodes: readonly GraphNode[], last: Step | undefined): string | undefined {
  const active = nodes.find((node) => node.status && ACTIVE.includes(node.status));
  const latest = nodes.find((node) => node.attempts.some((step) => step.id === last?.id));
  return (active ?? latest ?? nodes[0])?.id;
}

/** Build the graph; `run` is undefined to draw the manifest alone. */
export function buildGraph(
  manifest: readonly Stage[] | null | undefined,
  run: (StepRun & Pick<Schemas["RunDetail"], "steps"> & { finished: boolean }) | undefined,
  now: Date,
  moves: readonly Move[] = [],
): Graph {
  const recorded = {
    steps: run?.steps ?? [],
    end: run?.end ?? null,
    manifest: manifest ? [...manifest] : null,
  };
  const owners = foldedInto(recorded);
  const steps = inOrder(shownSteps(recorded));
  const ran = steps.map((step) => step.stage_id);
  // a stage only a move names (a project's own code ran it) has its node from the start, ahead of the run's own, so the
  // run going on moves no node
  const shape = shapeOf(manifest, [...moves.flatMap((move) => [move.source, move.target]), ...ran]);
  const passed = (stage: string) =>
    steps.findLast((step) => step.stage_id === stage)?.outcome === "passed";
  const places = run ? runPlaces(shape, steps) : versionPlaces(shape, moves);
  const nodes = places.map((place): GraphNode => {
    const { stage, attempts } = place;
    const declared = manifest?.find((other) => other.id === stage);
    const latest = attempts.at(-1);
    const node: GraphNode = {
      ...place,
      label: declared?.label ?? latest?.name ?? stage,
      executor: declared?.executor ?? latest?.executor,
      seconds: secondsOf(attempts, now),
      warnings: latest ? foldedWarnings(recorded, latest, owners) : [],
    };
    if (declared?.description) node.description = declared.description;
    if (run) {
      const unrun = unrunStatus(stage, shape, ran, passed, run.finished);
      node.status = nodeStatus(attempts, unrun, run);
      if (latest && isPausedStep(latest, run)) node.status = "paused";
    }
    const note = limitNote(attempts);
    if (note !== undefined) node.limitNote = note;
    return node;
  });
  const edges = edgesOf(shape, nodes, run ? { ran: nodesRan(places, steps) } : { moves });
  return { shape, nodes, edges, cursor: cursorOf(nodes, steps.at(-1)) };
}
