import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RunPage } from "@/routes/run";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { serveOutput } from "@/test/output";
import { http, server } from "@/test/server";

function step(fields: Partial<Schemas["StepOut"]>): Schemas["StepOut"] {
  return {
    id: "s1",
    run_id: "r1",
    stage_id: "implement",
    name: null,
    executor: "agent",
    attempt: 1,
    status: "finished",
    outcome: "passed",
    harness: "claude-code",
    model: "sonnet",
    queued_at: null,
    started_at: "2026-11-01T10:00:00Z",
    ended_at: "2026-11-01T10:10:00Z",
    wait_seconds: 0,
    tokens_in: 1000,
    tokens_out: 100,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0.4",
    usage_partial: false,
    turns: 12,
    peak_context_tokens: null,
    log_ref: null,
    transcript_ref: null,
    inputs: null,
    outputs: null,
    ...fields,
  };
}

const RUN: Schemas["RunDetail"] = {
  id: "r1",
  workflow_id: "run-gh-12-1",
  project_id: 1,
  task_key: "gh:o/r#12",
  task_title: "Run detail page",
  task_url: "https://github.com/o/r/issues/12",
  temporal_url: "http://localhost:8233/namespaces/default/workflows/run-gh-12-1",
  workflow_type: "standard",
  status: "running",
  outcome: null,
  complexity: null,
  trigger: "manual",
  started_by: "person",
  worker_version: "abc+def",
  home_sha: null,
  fact_version: "0.4.0",
  config_version: null,
  created_at: "2026-11-01T10:00:00Z",
  started_at: "2026-11-01T10:00:00Z",
  ended_at: null,
  machine_seconds: 1500,
  human_wait_seconds: 0,
  tokens_in: 3000,
  tokens_out: 300,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  cost_usd: "1.2",
  cost_unknown_steps: 0,
  human_touches: 0,
  outputs: [],
  prs: [],
  handoff_ref: null,
  manifest: [
    { id: "implement", label: "Implement", executor: "agent" },
    { id: "checks", label: "Checks", executor: "shell", loops_to: "implement" },
  ],
  steps: [
    step({ id: "s1" }),
    step({
      id: "s2",
      stage_id: "checks",
      executor: "shell",
      harness: null,
      outcome: "failed_checks",
      started_at: "2026-11-01T10:10:00Z",
      ended_at: "2026-11-01T10:12:00Z",
    }),
    step({
      id: "s3",
      attempt: 2,
      model: "opus",
      status: "running",
      outcome: null,
      started_at: "2026-11-01T10:12:00Z",
      ended_at: null,
    }),
  ],
};

/**
 * The run's API; `queued` is what the status query lists still queued, `steering` every instruction with where it is
 * (none: a run of an older version), and the POSTs received are returned.
 */
function serve(queued: string[] = [], steering: Schemas["SteeringStatus"][] = []) {
  const posts: { path: string; body: unknown }[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(RUN)),
    http.get("/api/v1/runs/{run_id}/status", ({ response }) =>
      response(200).json({ stage: "implement", attempt: 2, instructions: [...queued], steering }),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
    serveOutput("transcript", []).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/*", () => new HttpResponse(null, { status: 404 })), // no inputs
    http.post("/api/v1/runs/{run_id}/stop", async ({ request, response }) => {
      posts.push({ path: "stop", body: await request.json() });
      return response(202).json({ run_id: "r1", human_touches: 1, hold_error: "" });
    }),
    http.post("/api/v1/runs/{run_id}/instructions", async ({ request, response }) => {
      const body = await request.json();
      posts.push({ path: "instructions", body });
      queued.push(body.text);
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  return posts;
}

function Harness() {
  const [step, setStep] = useState<string>();
  return <RunPage runId="r1" project="demo" step={step} onStepChange={setStep} />;
}

test("Stop asks for a reason and sends it", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  const form = screen.getByRole("form", { name: "Stop run" });
  const confirm = within(form).getByRole("button", { name: "Stop run" });
  expect(confirm).toBeDisabled();
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "newer workflow" } });
  fireEvent.click(confirm);

  expect(await screen.findByText(/Stopping: the run ends stopped/)).toBeInTheDocument();
  expect(posts).toEqual([{ path: "stop", body: { reason: "newer workflow", force: false } }]);
});

test("Terminate at once needs no reason: the field goes and an empty reason is sent", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  const form = screen.getByRole("form", { name: "Stop run" });
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "typed first" } });
  fireEvent.click(within(form).getByRole("checkbox"));
  expect(within(form).queryByRole("textbox")).not.toBeInTheDocument();
  fireEvent.click(within(form).getByRole("button", { name: "Stop run" }));

  expect(await screen.findByText(/Stopped at once/)).toBeInTheDocument();
  expect(posts).toEqual([{ path: "stop", body: { reason: "", force: true } }]);
});

test("an added instruction shows queued until a step takes it", async () => {
  const posts = serve();
  renderWithRouter(<Harness />);

  fireEvent.click(await screen.findByRole("button", { name: "Add instruction" }));
  const form = screen.getByRole("form", { name: "Add instruction" });
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: "use the fixture" } });
  fireEvent.click(within(form).getByRole("button", { name: "Send instruction" }));

  const shown = await screen.findByRole("region", { name: "Queued instructions" });
  expect(shown).toHaveTextContent("Queued for the next agent step");
  expect(shown).toHaveTextContent("use the fixture");
  expect(posts).toEqual([{ path: "instructions", body: { text: "use the fixture" } }]);
});

test("the queued card lists only queued instructions, one card each, oldest first, scrolling long lines", async () => {
  const trace =
    'Traceback (most recent call last):\n  File "/workspace/src/a/very/long/path/widget.py", line 12';
  serve(
    [],
    [
      {
        id: "i1",
        text: "taken already",
        author: "octo",
        at: "2026-11-01T10:20:00Z",
        state: "delivered",
        delivery: "running_session",
        stage_id: "implement",
      },
      { id: "i2", text: trace, author: "octo", at: "2026-11-01T10:21:00Z", state: "queued" },
      { id: "i3", text: "no new deps", author: "ada", at: "2026-11-01T10:22:00Z", state: "queued" },
    ],
  );
  renderWithRouter(<Harness />);

  const queued = await screen.findByRole("region", { name: "Queued instructions" });
  const cards = within(queued).getAllByRole("listitem");
  expect(cards).toHaveLength(2); // the taken one left it
  expect(cards[0]).toHaveTextContent(/^octo.*Traceback/);
  expect(cards[1]).toHaveTextContent(/^ada.*no new deps$/);
  expect(queued).not.toHaveTextContent("taken already");
  // its lines as written, a long one scrolling sideways, never broken mid-token; no reading cap on the card
  const text = cards[0]?.querySelector("[data-instruction-text]");
  expect(text?.textContent).toBe(trace);
  expect(text).toHaveClass("whitespace-pre", "overflow-x-auto");
  expect(text?.className).not.toMatch(/break-all|wrap-anywhere|break-words/);
  expect(cards[0]?.className).not.toMatch(/reading/);
});

test("a row of the steps table opens the side panel with a tab per attempt of its stage", async () => {
  serve();
  renderWithRouter(<Harness />);

  const steps = await screen.findByRole("table", { name: "Steps" });
  const rows = within(steps).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.dataset.step)).toEqual(["s1", "s2", "s3"]); // in the order they ran
  const first = rows[0];
  if (!first) throw new Error("no step row");
  fireEvent.click(within(first).getByText("Passed")); // anywhere in the row

  const panel = screen.getByRole("complementary", { name: "Step Implement" });
  const attempts = within(panel).getByRole("tablist", { name: "Attempts" });
  const tabs = within(attempts).getAllByRole("tab");
  expect(tabs.map((tab) => tab.textContent)).toEqual(["Attempt 1", "Attempt 2"]);
  expect(tabs[0]).toHaveAttribute("aria-selected", "true");
  expect(within(panel).getByRole("tabpanel", { name: "Attempt 1" })).toHaveTextContent(
    "claude-code · sonnet",
  );

  fireEvent.click(within(panel).getByRole("tab", { name: "Attempt 2" }));
  expect(within(panel).getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const second = within(panel).getByRole("tabpanel", { name: "Attempt 2" });
  expect(second).toHaveTextContent("claude-code · opus");
  expect(second).toHaveTextContent("Running");
});

test("a graph node opens the side panel at its stage's latest attempt", async () => {
  serve();
  renderWithRouter(<Harness />);

  const graph = await screen.findByRole("region", { name: "Run graph" });
  fireEvent.click(within(graph).getByRole("button", { name: /^Implement, Running, 2 attempts/ }));

  const panel = screen.getByRole("complementary", { name: "Step Implement" });
  expect(within(panel).getByRole("tab", { name: "Attempt 2" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test("the open step closes on Escape and on a click on its row again, once its closing has played", async () => {
  serve();
  renderWithRouter(<Harness />);

  const steps = await screen.findByRole("table", { name: "Steps" });
  const row = () => within(steps).getAllByRole("row")[1];
  const open = () => {
    const first = row();
    if (!first) throw new Error("no step row");
    fireEvent.click(within(first).getByText("Passed"));
  };
  open();
  expect(screen.getByRole("complementary", { name: "Step Implement" })).toBeInTheDocument();
  fireEvent.keyDown(document, { key: "Escape" });
  await expect
    .poll(() => screen.queryByRole("complementary", { name: "Step Implement" }))
    .toBeNull();

  open();
  expect(screen.getByRole("complementary", { name: "Step Implement" })).toBeInTheDocument();
  open(); // the open row again
  await expect
    .poll(() => screen.queryByRole("complementary", { name: "Step Implement" }))
    .toBeNull();
});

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
    state: "open",
    merge_review: null,
  };
  const needs = {
    notification_id: 9,
    run_id: "r1",
    notification_type: "prs_ready",
    title: "gh:o/r#12: 1 PR ready for review",
    body: pr.url,
    task_key: "gh:o/r#12",
    link: pr.url,
    gate_id: null,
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
    expect(within(card).getByRole("link", { name: /Review PR #7/ })).toHaveAttribute(
      "href",
      pr.url,
    );
  }
  expect(screen.queryByRole("button", { name: /Approve|Reject/ })).toBeNull(); // GitHub ends a review, not fact
  expect(screen.queryByRole("link", { name: "Open the run" })).toBeNull(); // this is the run's page
});

test("a merged change set says beside its PRs how it merged; assumptions show, and no classification", async () => {
  serve();
  const pr = { repo: "o/r", number: 7, url: "https://github.com/o/r/pull/7", state: "merged" };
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
    effective_priority: "medium",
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
    task_hold: null,
    task_hold_detail: "",
    body: "",
    acceptance_criteria: [],
    needs: null,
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
        temporal_url: "",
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

test("a public view shows the run's actions and its gate's answer, each off with why", async () => {
  serve();
  const needs = {
    notification_id: 3,
    run_id: "r1",
    notification_type: "gate_waiting",
    title: "gh:o/r#12 waits for you at gate needs_human-1",
    body: "Ship the plan?",
    task_key: "gh:o/r#12",
    link: null,
    gate_id: "needs_human-1",
    human_need: "instruction" as const,
  };
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json({ ...RUN, needs })),
  );
  renderWithRouter(asReader(<Harness />));

  await expectReadOnly(await screen.findByRole("button", { name: "Add instruction" }));
  // the header's Stop, then the card's beside Answer
  for (const stop of await screen.findAllByRole("button", { name: "Stop" })) {
    await expectReadOnly(stop);
  }
  await expectReadOnly(screen.getByRole("button", { name: "Answer" }));
  await expectReadOnly(screen.getByLabelText("Your answer"));
});
