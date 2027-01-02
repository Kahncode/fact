import { expect, test } from "vitest";

import { buildGraph, type Graph } from "@/lib/run-graph";
import { STANDARD, stepsOf } from "@/test/run-graph";

const NOW = new Date("2026-11-01T12:00:00Z");

const graphOf = (stages: string[], endedBy?: string) => {
  const end = endedBy ? { stage: endedBy, attempt: 1, cause: "not_passed" as const } : null;
  const run = { steps: stepsOf(...stages), end, outcome: null, finished: end !== null };
  return buildGraph(STANDARD, run, NOW);
};
const statusOf = (graph: Graph, stage: string) =>
  graph.nodes.find((node) => node.stage === stage)?.status;
const edges = (graph: Graph, route: string) =>
  graph.edges.filter((edge) => edge.route === route).map((e) => `${e.source}->${e.target}`);
const taken = (graph: Graph) =>
  graph.edges
    .filter((edge) => edge.count > 0 && edge.route !== "stem")
    .map((e) => `${e.source}->${e.target}`);

const ids = (graph: Graph) => graph.nodes.map((node) => node.id);

test("before any run the graph has the ways back the workflow declares", () => {
  const graph = buildGraph(STANDARD, undefined, NOW);

  expect(edges(graph, "loop")).toEqual(["lint->implement", "test->implement"]);
  expect(edges(graph, "back")).toEqual([
    "address->lint",
    "fix_ci->open_pr",
    "review_reply->implement",
    "sync_base->wait_for_ci",
    "resolve_conflicts->wait_for_ci",
  ]);
  expect(edges(graph, "next")).toContain("review->learn"); // past the alternative step between them
  expect(edges(graph, "stem")).toContain("review->address");
});

test("a run has the ways back it took alone, with how often", () => {
  const graph = graphOf(["implement", "lint!", "implement", "lint!", "implement", "lint", "test"]);

  expect(edges(graph, "back")).toEqual([]);
  expect(graph.edges.filter((edge) => edge.route === "loop")).toEqual([
    expect.objectContaining({ id: "lint->implement", count: 2 }),
  ]);
  expect(taken(graph)).toEqual(["implement->lint", "lint->test", "lint->implement"]);
});

test("a version's graph has the moves its runs made, and the steps they reached", () => {
  const moves = [
    { source: "lint", target: "publish" }, // a stage the manifest does not list
    { source: "review", target: "needs_human" },
    { source: "needs_human", target: "learn" },
    { source: "test", target: "implement" },
    { source: "review", target: "address" },
  ];
  const graph = buildGraph(STANDARD, undefined, NOW, moves);

  expect(edges(graph, "loop")).toEqual(["test->implement"]);
  expect(edges(graph, "back")).toContain("lint->publish");
  expect(edges(graph, "stem")).toContain("review->needs_human@review");
  expect(ids(graph)).toContain("publish");
  // a step no run needed yet stays, with the way back it declares; a hidden one does not
  expect(edges(graph, "back")).toContain("fix_ci->open_pr");
  expect(ids(graph)).not.toContain("fact_check");
});

test("a folded step is no node, unless the run ended on it", () => {
  const graph = graphOf(["learn", "push", "open_pr"]);
  expect(ids(graph)).not.toContain("push");
  expect(taken(graph)).toEqual(["learn->open_pr"]);

  expect(statusOf(graphOf(["learn", "push!"], "push"), "push")).toBe("failed");
});

test("a stage hidden until it started hangs under its stage, and only where it ran", () => {
  const hidden = { hidden_until_started: true, leaves_from: "test", returns_to: "implement" };
  const manifest = STANDARD.map((stage) =>
    stage.id === "fact_check" ? { ...stage, ...hidden } : stage,
  );
  const drawn = (ran: string[] | undefined, moves: { source: string; target: string }[] = []) => {
    const run = ran && { steps: stepsOf(...ran), outcome: null, finished: false };
    return buildGraph(manifest, run, NOW, moves);
  };

  expect(ids(drawn(undefined))).not.toContain("fact_check");
  expect(edges(drawn(undefined), "back")).not.toContain("fact_check->implement"); // no edge to a node not drawn
  expect(ids(drawn(["test", "review"]))).not.toContain("fact_check");
  expect(edges(drawn(["test", "fact_check", "review"]), "stem")).toContain("test->fact_check");
  const moves = [{ source: "test", target: "fact_check" }];
  expect(ids(drawn(undefined, moves))).toContain("fact_check");
});

test("stages the manifest does not list keep their places as the run reaches them", () => {
  const moves = [
    { source: "lint", target: "zeta" },
    { source: "implement", target: "alpha" },
  ];
  const stagesOf = (ran: string[]) =>
    buildGraph(
      STANDARD,
      { steps: stepsOf(...ran), outcome: null, finished: false },
      NOW,
      moves,
    ).nodes.map((node) => node.stage);

  expect(stagesOf(["implement", "alpha"])).toEqual(stagesOf(["implement"]));
});

test("a question hangs under the stage that asked, and the run goes on from there", () => {
  const graph = graphOf(["review", "checkpoint", "needs_human", "answer", "learn"]);

  expect(edges(graph, "stem")).toEqual(
    expect.arrayContaining(["review->needs_human@review", "review->answer@review"]),
  );
  expect(taken(graph)).toEqual(["review->learn"]);
});

test.each([
  { cause: "runner_disconnected", status: "paused" },
  { cause: "usage_reserve", status: "running" }, // that one stops between steps: the step still goes
] as const)("a step going when its run is paused by $cause is $status", ({ cause, status }) => {
  const steps = stepsOf("implement").map((step) => ({
    ...step,
    status: "running" as const,
    outcome: null,
  }));
  const paused = { cause, until: null, pool: null, machine_id: "build-01" };
  const graph = buildGraph(STANDARD, { steps, paused, outcome: null, finished: false }, NOW);
  expect(statusOf(graph, "implement")).toBe(status);
  expect(graph.cursor).toBe("implement");
});

test("a checkpoint is no node: its warning is on the step it follows, and the run is not at it", () => {
  const steps = stepsOf("implement", "checkpoint", "lint", "implement", "checkpoint").map((step) =>
    step.id === "checkpoint-2" ? { ...step, outputs: { warning: "the push failed" } } : step,
  );
  const graph = buildGraph(STANDARD, { steps, outcome: null, finished: false }, NOW);

  expect(statusOf(graph, "checkpoint")).toBeUndefined();
  expect(graph.nodes.filter((node) => node.warnings.length > 0)).toEqual([
    expect.objectContaining({ stage: "implement", warnings: ["the push failed"] }),
  ]);
  expect(graph.cursor).toBe("implement");
  expect(taken(graph)).toEqual(["implement->lint", "lint->implement"]);
});

test.each([
  { ran: ["implement"], finished: false, address: "not_started" },
  { ran: ["implement", "review"], finished: false, address: "not_started" }, // it may still be next
  { ran: ["review", "learn"], finished: false, address: "not_needed" },
  { ran: ["review", "learn", "implement", "review"], finished: false, address: "not_started" },
  { ran: ["review", "learn", "review!"], finished: false, address: "not_started" },
  { ran: ["implement", "learn"], finished: false, address: "not_needed" }, // the review was passed over
  { ran: ["implement"], finished: true, address: "not_needed" },
  { ran: ["review", "address"], finished: true, address: "passed" },
])("after $ran (finished: $finished) an alternative path is $address", (row) => {
  const graph = buildGraph(
    STANDARD,
    { steps: stepsOf(...row.ran), outcome: null, finished: row.finished },
    NOW,
  );
  expect(statusOf(graph, "address")).toBe(row.address);
});

test("a main-path stage passed over is skipped", () => {
  const going = graphOf(["implement", "review"]);
  expect(statusOf(going, "lint")).toBe("skipped");
  expect(statusOf(going, "learn")).toBe("not_started");
});

test("a run that jumps ahead takes one edge over the stages it passed, never theirs", () => {
  const graph = graphOf(["implement", "follow_ups"]);

  expect(edges(graph, "jump")).toEqual(["implement->follow_ups"]);
  expect(taken(graph)).toEqual(["implement->follow_ups"]);
});

test("a step off the main path hangs under the stage it ran after, and where it is declared", () => {
  const graph = graphOf([
    ...["setup", "sync_base!", "resolve_conflicts", "sync_base", "setup", "implement"],
    ...["merge", "sync_base", "wait_for_ci"],
  ]);
  const attempts = Object.fromEntries(graph.nodes.map((n) => [n.id, n.attempts.map((s) => s.id)]));

  expect(attempts["sync_base@setup"]).toEqual(["sync_base-1", "sync_base-2"]);
  expect(attempts["resolve_conflicts@setup"]).toEqual(["resolve_conflicts-1"]);
  expect(attempts.sync_base).toEqual(["sync_base-3"]);
  expect(statusOf(graph, "resolve_conflicts")).toBe("not_needed"); // the declared one, under Merge
  expect(edges(graph, "back")).toEqual(["sync_base@setup->setup", "sync_base->wait_for_ci"]);
  expect(taken(graph)).toEqual([
    "setup->implement",
    "sync_base@setup->setup",
    "implement->merge",
    "sync_base->wait_for_ci",
  ]);
});

/** A run whose review asked for changes (a gate ended `needs_human`), then the step after it. */
const afterReview = () =>
  stepsOf("wait_for_review", "review_reply").map((step) =>
    step.stage_id === "wait_for_review"
      ? { ...step, executor: "gate" as const, outcome: "needs_human" as const }
      : { ...step, status: "running" as const, outcome: null, ended_at: null },
  );

test("a gate that is over while the run goes on is not approved, and the run is past it", () => {
  const graph = buildGraph(STANDARD, { steps: afterReview(), outcome: null, finished: false }, NOW);

  expect(statusOf(graph, "wait_for_review")).toBe("not_approved");
  expect(graph.cursor).toBe("review_reply");
});

test.each([
  { endedAt: 1, status: "waiting" },
  { endedAt: 2, status: "not_approved" }, // another attempt of the stage ended the run
])("a finished gate of a run needing a person at attempt $endedAt is $status", (row) => {
  const steps = afterReview().slice(0, 1);
  const end = { stage: "wait_for_review", attempt: row.endedAt, cause: "not_passed" as const };
  const run = { steps, end, outcome: "needs_human" as const, finished: true };

  expect(statusOf(buildGraph(STANDARD, run, NOW), "wait_for_review")).toBe(row.status);
});

test.each([
  { outcome: "needs_human", status: "waiting" }, // an agent that is blocked is no gate
  { outcome: "stopped", status: "stopped" },
] as const)("an agent step that ended $outcome is $status", ({ outcome, status }) => {
  const steps = stepsOf("implement").map((step) => ({ ...step, outcome }));
  const graph = buildGraph(STANDARD, { steps, outcome: null, finished: true }, NOW);

  expect(statusOf(graph, "implement")).toBe(status);
  expect(statusOf(graph, "lint")).toBe("skipped");
});
