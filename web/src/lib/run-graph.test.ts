import { expect, test } from "vitest";

import { buildGraph, type Graph } from "@/lib/run-graph";
import { STANDARD, stepsOf } from "@/test/run-graph";

const NOW = new Date("2026-11-01T12:00:00Z");

const graphOf = (stages: string[], finished = false) =>
  buildGraph(STANDARD, { steps: stepsOf(...stages), finished }, NOW);
const statusOf = (graph: Graph, stage: string) =>
  graph.nodes.find((node) => node.stage === stage)?.status;
const edges = (graph: Graph, route: string) =>
  graph.edges.filter((edge) => edge.route === route).map((e) => `${e.source}->${e.target}`);
const taken = (graph: Graph) =>
  graph.edges.filter((edge) => edge.taken).map((e) => `${e.source}->${e.target}`);

test("the edges are the moves the workflow declares, whatever the run did", () => {
  const graph = graphOf(["implement", "test"]); // a move no declaration has

  expect(edges(graph, "loop")).toEqual([
    "lint->implement",
    "test->implement",
    "fact_check->implement",
  ]);
  expect(edges(graph, "next")).toContain("review->learn"); // past the alternative path between them
  expect(edges(graph, "leave")).toEqual([
    "review->address",
    "wait_for_ci->fix_ci",
    "wait_for_ci->rerun_ci",
    "wait_for_review->review_reply",
    "merge->sync_base",
    "merge->resolve_conflicts",
  ]);
  expect(edges(graph, "return")).toEqual([
    "address->lint",
    "fix_ci->open_pr",
    "rerun_ci->wait_for_ci",
    "sync_base->wait_for_ci",
    "resolve_conflicts->wait_for_ci",
  ]);
  expect(graph.edges.some((edge) => edge.source === "implement" && edge.target === "test")).toBe(
    false,
  );
  expect(edges(graph, "ask")).toEqual([]);
});

test("a move only the version's runs know is drawn too, unless the declarations already say it", () => {
  const moves = [
    { source: "implement", target: "test" },
    { source: "lint", target: "publish" }, // a stage the manifest does not list
    { source: "review", target: "needs_human" },
    { source: "needs_human", target: "learn" }, // no edge leaves the box
    { source: "test", target: "implement" }, // declared: the loop
    { source: "review_reply", target: "implement" }, // said by the note
  ];
  const graph = buildGraph(STANDARD, undefined, NOW, moves);

  expect(edges(graph, "move")).toEqual(["implement->test", "lint->publish"]);
  expect(edges(graph, "ask")).toEqual(["review->needs_human"]);
  expect(edges(graph, "loop")).toContain("test->implement");
  expect(graph.nodes.map((node) => node.stage)).toContain("publish");
});

test("stages the manifest does not list keep their places as the run reaches them", () => {
  const moves = [
    { source: "lint", target: "zeta" },
    { source: "implement", target: "alpha" },
  ];
  const stagesOf = (ran: string[]) =>
    buildGraph(STANDARD, { steps: stepsOf(...ran), finished: false }, NOW, moves).nodes.map(
      (node) => node.stage,
    );

  expect(stagesOf(["implement", "alpha"])).toEqual(stagesOf(["implement"]));
});

test("a run that asked draws the edge from the stage that asked, and goes on from there", () => {
  const graph = graphOf(["review", "checkpoint", "needs_human", "answer", "learn"]);

  expect(edges(graph, "ask")).toEqual(["review->needs_human"]);
  expect(taken(graph).sort()).toEqual([
    "needs_human->answer",
    "review->learn",
    "review->needs_human",
  ]);
});

test("a checkpoint is no node: its warning is on the step it follows, and the run is not at it", () => {
  const steps = stepsOf("implement", "checkpoint", "lint", "implement", "checkpoint").map((step) =>
    step.id === "checkpoint-2" ? { ...step, outputs: { warning: "the push failed" } } : step,
  );
  const graph = buildGraph(STANDARD, { steps, finished: false }, NOW);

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
  expect(statusOf(graphOf(row.ran, row.finished), "address")).toBe(row.address);
});

test("a main-path stage passed over is skipped, and the box not needed only once the run ended", () => {
  const going = graphOf(["test", "review"]);
  expect(statusOf(going, "fact_check")).toBe("skipped");
  expect(statusOf(going, "learn")).toBe("not_started");
  expect(statusOf(going, "needs_human")).toBe("not_started");
  expect(statusOf(graphOf(["test"], true), "needs_human")).toBe("not_needed");
});
