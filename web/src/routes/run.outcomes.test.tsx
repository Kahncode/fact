import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RunPage } from "@/routes/run";
import { Harness, RUN, serve, step } from "@/routes/run.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("a run waiting for review asks for the review on its page and in its step's panel, never for an answer", async () => {
  serve();
  const review = step({
    id: "s4",
    stage_id: "wait_for_review",
    executor: "gate",
    status: "waiting",
    outcome: null,
    harness: null,
    outputs: {
      gate_id: "wait_for_review-1",
      stage: "wait_for_review",
      details: { summary: "Review" },
    },
  });
  const pr = {
    repo: "o/r",
    number: 7,
    url: "https://github.com/o/r/pull/7",
    state: "open" as const,
    merge_review: null,
  };
  const needs = {
    notification_id: 9,
    run_id: "r1",
    notification_type: "prs_ready" as const,
    title: "gh:o/r#12: PR #7 is ready for your review",
    body: pr.url,
    task_key: "gh:o/r#12",
    link: pr.url,
    gate_id: null,
    review_reasons: ["touches the API"],
  };
  const waiting = {
    ...RUN,
    status: "waiting" as const,
    steps: [...RUN.steps, review],
    prs: [pr],
    needs,
  };
  server.use(http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(waiting)));
  renderWithRouter(<RunPage runId="r1" project="demo" step="s4" onStepChange={() => undefined} />);

  const panel = await screen.findByRole("complementary", { name: /Step/ });
  for (const where of [panel, screen.getByRole("main")]) {
    const card = within(where).getAllByRole("region", { name: "Needs you" })[0];
    if (!card) throw new Error("no Needs you card");
    expect(within(card).getByRole("list", { name: "Why a review" })).toHaveTextContent(
      "touches the API",
    );
    expect(within(card).getByRole("link", { name: /Review PR #7/ })).toHaveAttribute(
      "href",
      pr.url,
    );
  }
  expect(screen.queryByRole("button", { name: /Approve|Decline/ })).toBeNull(); // GitHub ends a review, not fact
  expect(screen.queryByRole("link", { name: "Open the run" })).toBeNull(); // this is the run's page
});

test("a merged change set says beside its PRs how it merged; assumptions show, and no classification", async () => {
  serve();
  const pr = {
    repo: "o/r",
    number: 7,
    url: "https://github.com/o/r/pull/7",
    state: "merged" as const,
  };
  const classify = step({
    id: "s4",
    stage_id: "label_prs",
    executor: "github",
    outputs: { classification: { route: "human_review", reasons: ["api change"] } },
  });
  const assumed = step({ id: "s5", outputs: { assumptions: ["The default is squash"] } });
  const merged = {
    ...RUN,
    status: "finished" as const,
    outcome: "succeeded" as const,
    steps: [...RUN.steps, classify, assumed],
    prs: [{ ...pr, merge_review: "auto_merged" as const }],
  };
  server.use(http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(merged)));
  renderWithRouter(<Harness />);

  const prs = await screen.findByRole("list", { name: "Pull requests" });
  // what happened (merged with no one's review), not what classify predicted
  expect(within(prs).getByRole("listitem", { name: "How it merged" })).toHaveTextContent(
    "Auto merged",
  );
  expect(screen.getByRole("group", { name: "Assumptions" })).toHaveTextContent(
    "The default is squash",
  );
  expect(screen.queryByText(/Classification/)).not.toBeInTheDocument();
});

test("the task's newest run, failed, starts the task again with Run now", async () => {
  serve();
  const failed: Schemas["RunDetail"] = { ...RUN, status: "finished", outcome: "failed", steps: [] };
  const task: Schemas["TaskDetail"] = {
    key: "gh:o/r#12",
    id: "12",
    title: "Run detail page",
    state: "ready",
    blocked_by: [],
    labels: ["fact:ready"],
    type: "feature",
    complexity: "standard",
    priority: "medium",
    depends_on: [],
    parent: null,
    sub_issues: [],
    url: null,
    last_run: null,
    queue: "next",
    position: 1,
    hold: null,
    hold_detail: "",
    failed_runs: 1,
    waits_on_hidden: false,
    task_hold: null,
    task_hold_detail: "",
    body: "",
    acceptance_criteria: [],
    needs: null,
    can_benchmark: false,
    runs: [failed],
  };
  let started: unknown;
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(failed)),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) => response(200).json(task)),
    http.post("/api/v1/runs", async ({ request, response }) => {
      started = await request.json();
      return response(201).json({
        project: "demo",
        run_id: "r2",
        workflow_id: "run-gh-12-2",
        workflow_type: "standard",
      });
    }),
  );
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Run now" }));
  const form = await screen.findByRole("form", { name: "Run now" });
  fireEvent.change(within(form).getByRole("textbox", { name: /^Instructions for the next run/ }), {
    target: { value: "  The flaky test is fixed on main.  " },
  });
  fireEvent.click(within(form).getByRole("button", { name: "Start" }));

  await expect
    .poll(() => started)
    .toMatchObject({
      task_key: "gh:o/r#12",
      project: "demo",
      instructions: "The flaky test is fixed on main.",
    });
});

test("a run held for a deployment approval says where to give it, never asks for a review", async () => {
  serve();
  const job = {
    check: "plan",
    environment: "production",
    url: "https://github.com/o/r/actions/runs/9",
    pr: "https://github.com/o/r/pull/7",
  };
  const held = step({
    id: "s4",
    stage_id: "wait_for_review",
    executor: "gate",
    status: "waiting",
    outcome: null,
    harness: null,
    outputs: { gate_id: "wait_for_review-1", details: { awaiting_approval: [job] } },
  });
  const needs = {
    notification_id: 9,
    run_id: "r1",
    notification_type: "deployment_approval" as const,
    title: "gh:o/r#12: PR #7 waits for a deployment approval",
    body: "",
    task_key: "gh:o/r#12",
    link: job.url,
    gate_id: null,
  };
  const waiting = { ...RUN, status: "waiting" as const, steps: [...RUN.steps, held], needs };
  server.use(http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(waiting)));
  renderWithRouter(<RunPage runId="r1" project="demo" onStepChange={() => undefined} />);

  const link = await screen.findByRole("link", { name: "Approve production" });
  expect(link).toHaveAttribute("href", job.url);
  expect(screen.getByText(/^Waiting for a deployment approval: production on/)).toBeVisible();
  expect(screen.queryByText(/waits? for (your|a) review/i)).toBeNull();
});

test("a run whose machine is gone reads Paused, and so does the step it was at, everywhere it shows", async () => {
  serve();
  const paused = {
    cause: "runner_disconnected" as const,
    until: null,
    pool: "demo/linux",
    machine_id: "build-01",
  };
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json({ ...RUN, paused })),
  );
  renderWithRouter(<RunPage runId="r1" project="demo" step="s3" onStepChange={() => undefined} />);

  expect(await screen.findByText("Runner build-01 is disconnected")).toBeVisible();
  const steps = screen.getByRole("table", { name: "Steps" });
  expect(within(steps).getAllByText("Paused")).toHaveLength(1);
  // the header, the graph's node, the table's row, the panel's summary and its details
  expect((await screen.findAllByText("Paused")).length).toBeGreaterThanOrEqual(4);
  expect(screen.queryByText("Running")).toBeNull();
});
