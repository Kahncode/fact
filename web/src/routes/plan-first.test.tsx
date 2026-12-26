import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { GateChat } from "@/components/gate-chat/gate-chat";
import { PLAN_THIS_TASK } from "@/components/plan/task-first-message";
import { PlanningChat } from "@/routes/plan";
import { NewPlanningChat } from "@/routes/plan-new";
import { KEY, PROPOSAL, RUN, SESSION, STARTED, TASK, output, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A chat Plan or Chat opened on a task or a gate starts empty (docs/spec/ui-chats.md, A chat on a task or a gate): its
// session is prepared once as the page opens, nothing starts, and the first message starts the run.

const ISSUE = "gh:acme/app#3";
const DISCARDED: Schemas["RunDetail"] = {
  ...RUN,
  status: "finished",
  outcome: "stopped",
  started_at: "2026-11-29T08:00:01Z",
  outputs: [{ ...output("proposal", PROPOSAL), state: "discarded" }],
};

/** Serve the issue with `runs`; return the prepares asked and the starts' messages. */
function serveIssue(runs: Schemas["RunOut"][], state: Schemas["TaskDetail"]["state"] = "idea") {
  const prepared: (string | null | undefined)[] = [];
  const started: (string | undefined)[] = [];
  const issue: Schemas["TaskDetail"] = {
    ...TASK,
    key: ISSUE,
    title: "Sign in with GitHub",
    state,
    runs,
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) => response(200).json(issue)),
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", async ({ request, response }) => {
      prepared.push((await request.json())?.task_key);
      return response(200).json({ prepared: true });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ request, response }) => {
      started.push((await request.json())?.message);
      return response(201).json({ key: ISSUE, run: STARTED });
    }),
  );
  return { prepared, started };
}

test.each([
  ["no planning run", []],
  ["its draft discarded", [DISCARDED]],
])(
  "a tracker task with %s opens its empty chat, prepared once, and Plan this task is its first message",
  async (_case, runs) => {
    const { prepared, started } = serveIssue(runs);
    renderWithRouter(<PlanningChat project="acme" taskKey={ISSUE} />);

    expect(await screen.findByRole("heading", { name: "Sign in with GitHub" })).toBeInTheDocument();
    await expect.poll(() => prepared).toEqual([ISSUE]);
    expect(started).toEqual([]); // opening starts nothing

    fireEvent.click(screen.getByRole("button", { name: PLAN_THIS_TASK }));

    await expect.poll(() => started).toEqual([PLAN_THIS_TASK]);
    expect(prepared).toEqual([ISSUE]);
  },
);

test("a held task's chat has no panel before anything is proposed", async () => {
  serveIssue([], "needs_human");
  renderWithRouter(<PlanningChat project="acme" taskKey={ISSUE} />);

  expect(await screen.findByRole("heading", { name: "Sign in with GitHub" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Plan" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull();
});

test("a held task's started chat has no panel and no Commit plan with nothing proposed", async () => {
  const run = { ...RUN, steps: [] };
  serve({ ...SESSION, output: null }, run);
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, state: "needs_human", runs: [run] }),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  // Pause is on once the session is read and waits for the person
  await expect.poll(() => screen.queryByRole("button", { name: "Pause" })).toBeEnabled();
  expect(screen.queryByRole("region", { name: "Plan" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull();
});

test("a new chat opened with a message prefills it, editable, and prepares its session", async () => {
  const prepared: unknown[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", async ({ request, response }) => {
      prepared.push(await request.json());
      return response(200).json({ prepared: true });
    }),
  );
  renderWithRouter(<NewPlanningChat project="acme" />, "/", { message: "main is red: lint" });

  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue("main is red: lint");
  await expect.poll(() => prepared).toEqual([{ task_key: null }]);
});

const GATE_KEY = "fact:acme/gate-r1.needs_human-1";
const EMPTY_GATE: Schemas["GateChat"] = {
  key: GATE_KEY,
  project: "acme",
  run_id: null,
  running: false,
  gate_run_id: "r1",
  gate_project: "acme",
  gate_id: "needs_human-1",
  gate_open: true,
  task_key: "gh:acme/home#7",
  holds_plan: false,
  question: "Should the export keep the old column names?",
  human_need: "instruction",
};

test("a gate's chat with no run shows what the gate asks, is prepared once, and Send starts it with the message", async () => {
  const prepared: string[] = [];
  const started: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: EMPTY_GATE.task_key, title: "Version the exports" }),
    ),
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json(EMPTY_GATE),
    ),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}/chat/prepare", ({ params, response }) => {
      prepared.push(`${params.run_id}/${params.gate_id}`);
      return response(200).json({ prepared: true });
    }),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}/chat", async ({ request, response }) => {
      started.push((await request.json()).message);
      return response(201).json({ ...EMPTY_GATE, run_id: "c1", running: true });
    }),
  );
  renderWithRouter(<GateChat project="acme" taskKey={GATE_KEY} />);

  // named by the run's task, never by the gate's id
  expect(await screen.findByRole("heading", { name: "Version the exports" })).toBeVisible();
  expect(
    (await screen.findAllByText("Should the export keep the old column names?")).length,
  ).toBeGreaterThan(0);
  await expect.poll(() => prepared).toEqual(["r1/needs_human-1"]);
  expect(started).toEqual([]);
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Do we need an app or just a token?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await expect.poll(() => started).toEqual(["Do we need an app or just a token?"]);
});
