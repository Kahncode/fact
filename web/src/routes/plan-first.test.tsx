import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { GateChat } from "@/components/gate-chat/gate-chat";
import { PlanningChat } from "@/routes/plan";
import { NewPlanningChat } from "@/routes/plan-new";
import { KEY, PROPOSAL, RUN, SESSION, STARTED, TASK, output, serve } from "@/routes/plan.fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A chat on a task or a gate opened by its link, or after a discard, starts nothing (docs/spec/planning-sessions.md,
// Starting): its default message is in the field, editable, and Send starts the run.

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
  "a tracker task with %s starts nothing: its default message is in the field, and Send starts it",
  async (_case, runs) => {
    const { prepared, started } = serveIssue(runs);
    renderWithRouter(<PlanningChat project="acme" taskKey={ISSUE} />);

    expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue("Plan this task.");
    expect(screen.getByRole("status")).toHaveTextContent("Not started");
    expect(started).toEqual([]);
    expect(prepared).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await expect.poll(() => started).toEqual(["Plan this task."]);
  },
);

test("typing in a chat not started prepares its session, once", async () => {
  const { prepared } = serveIssue([]);
  renderWithRouter(<PlanningChat project="acme" taskKey={ISSUE} />);

  const field = await screen.findByRole("textbox", { name: "Message" });
  fireEvent.change(field, { target: { value: "Plan this" } });
  fireEvent.change(field, { target: { value: "Plan this with care" } });

  await expect.poll(() => prepared).toEqual([ISSUE]);
});

test("a held task's chat has no panel before anything is proposed", async () => {
  serveIssue([], "needs_human");
  renderWithRouter(<PlanningChat project="acme" taskKey={ISSUE} />);

  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue(
    "Why is this held, and what should I do?",
  );
  expect(screen.queryByRole("region", { name: "Plan" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Commit / })).toBeNull();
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
  const more = await openMore();
  await expect.poll(() => more.queryByRole("button", { name: "Pause" })).toBeEnabled();
  expect(screen.queryByRole("region", { name: "Plan" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Commit / })).toBeNull();
});

test("a new chat has no default message, and waits", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
  );
  renderWithRouter(<NewPlanningChat project="acme" />);

  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue("");
  expect(screen.getByRole("status")).toHaveTextContent("Not started");
});

test("a new chat no runner pool can run says what is missing, and Send stays off", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false, blocked: "No runner pool has Claude Code" }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
  );
  renderWithRouter(<NewPlanningChat project="acme" />);

  await screen.findByText("This chat cannot start: No runner pool has Claude Code.");
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: "Go" } });

  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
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

test("a gate's chat with no run shows what the gate asks and the default message, and Send starts it with what the person wrote", async () => {
  const started: (string | undefined)[] = [];
  const prepared: (string | null | undefined)[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: EMPTY_GATE.task_key, title: "Version the exports" }),
    ),
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json(EMPTY_GATE),
    ),
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", async ({ request, response }) => {
      prepared.push((await request.json())?.task_key);
      return response(200).json({ prepared: true });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ request, response }) => {
      started.push((await request.json())?.message);
      return response(201).json({ key: GATE_KEY, run: STARTED });
    }),
  );
  renderWithRouter(<GateChat project="acme" taskKey={GATE_KEY} />);

  // named by the run's task, never by the gate's id
  expect(await screen.findByRole("heading", { name: "Version the exports" })).toBeVisible();
  expect(
    (await screen.findAllByText("Should the export keep the old column names?")).length,
  ).toBeGreaterThan(0);
  const field = screen.getByRole("textbox", { name: "Message" });
  expect(field).toHaveValue("Help me answer this.");
  expect(started).toEqual([]);
  fireEvent.change(field, {
    target: { value: "Do we need an app or just a token?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await expect.poll(() => started).toEqual(["Do we need an app or just a token?"]);
  expect(prepared).toContain(GATE_KEY);
});

test("a gate's chat whose draft was discarded holds the default message again", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: EMPTY_GATE.task_key }),
    ),
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json({ ...EMPTY_GATE, run_id: DISCARDED.id }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(DISCARDED)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<GateChat project="acme" taskKey={GATE_KEY} />);

  await expect
    .poll(() => screen.queryByRole("textbox", { name: "Message" }))
    .toHaveValue("Help me answer this.");
  expect(screen.queryByRole("region", { name: "Plan" })).toBeNull(); // the plan discarded is gone
});
