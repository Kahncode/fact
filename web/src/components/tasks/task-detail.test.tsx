import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { runDetail, taskPage } from "@/test/fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("a task held for a human is Done from its Needs you card, not with Run now", async () => {
  let released: string | undefined;
  let sent: unknown;
  let answer: () => void = () => undefined;
  const answered = new Promise<void>((resolve) => {
    answer = resolve;
  });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/release",
      async ({ params, request, response }) => {
        released = params.key;
        sent = await request.json();
        await answered;
        return response(200).json({ ...HELD, state: "ready", labels: ["fact:ready"] });
      },
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={HELD} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  const runNow = screen.getByRole("button", { name: "Run now" });
  const wrapper = runNow.parentElement ?? runNow;
  const why = String(HELD.run_now_refusal);
  expect(runNow).toBeDisabled();
  // why, in the API's words: Run now's tooltip only, never a line under it
  expect(screen.queryByText(why)).not.toBeInTheDocument();
  fireEvent.focus(wrapper);
  expect(await screen.findByRole("tooltip")).toHaveTextContent(why);
  fireEvent.blur(wrapper);
  const done = within(card).getByRole("button", { name: "Done" });
  // what the person did, for the task's next run: optional, sent with the release
  fireEvent.change(within(card).getByRole("textbox", { name: /^Instructions \(optional\)/ }), {
    target: { value: " I rotated the key. " },
  });
  fireEvent.click(done);
  // the click answers at once: Done is busy until the release settles
  await waitFor(() => {
    expect(released).toBe("gh:acme/app#1");
  });
  expect(sent).toEqual({ instructions: "I rotated the key." });
  expect(done).toHaveAttribute("aria-busy", "true");
  expect(done).toBeDisabled();
  answer();
  await waitFor(() => {
    expect(done).not.toHaveAttribute("aria-busy");
  });
  expect(within(screen.getByLabelText("About the task")).getByText(/^Held/)).toHaveTextContent(
    "Held: Needs you · Project paused",
  );
});

test("a task whose run asks a question is answered on the task's page, as in the inbox", async () => {
  let answered: unknown;
  const needs = {
    notification_id: 3,
    run_id: "r1",
    notification_type: "gate_waiting" as const,
    title: "gh:acme/app#1 needs your answer",
    body: "Ship the plan?",
    task_key: "gh:acme/app#1",
    link: null,
    gate_id: "needs_human-1",
    human_need: "instruction" as const,
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({}))),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      answered = { gate: params.gate_id, ...(await request.json()) };
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "running", needs }} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent(/^Needs instruction\. The agent has a question\.Ship the plan\?/);
  expect(card).not.toHaveTextContent("inbox");
  // the run is open: Answer or Stop it, never Approve or Decline
  expect((await openMore(card)).getByRole("button", { name: "Stop" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: /Approve|Decline/ })).toBeNull();
  const answer = within(card).getByRole("button", { name: "Answer" });
  expect(answer).toBeDisabled(); // an answer says something
  fireEvent.change(within(card).getByLabelText("Your answer"), { target: { value: "go" } });
  fireEvent.click(answer);
  await waitFor(() => {
    expect(answered).toEqual({ gate: "needs_human-1", decision: "approve", note: "go" });
  });
});

test("a question whose run failed keeps its card and its options, with no run to stop", async () => {
  const needs = {
    notification_id: 3,
    run_id: "r1",
    notification_type: "gate_waiting" as const,
    title: "gh:acme/app#1 needs your answer",
    body: "Which provider first?",
    task_key: "gh:acme/app#1",
    link: null,
    gate_id: "needs_human-1",
    human_need: "instruction" as const,
    options: [
      { label: "Google", meaning: "Most sign-ups.", recommended: true },
      { label: "GitLab", meaning: "Two teams asked.", recommended: false },
    ],
  };
  const failed = runDetail({ status: "finished", outcome: "failed" });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(failed)),
  );
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, needs }} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(within(card).getByRole("button", { name: /Google/ })).toBeEnabled();
  expect(within(card).getByRole("button", { name: "Answer" })).toBeInTheDocument();
  await waitFor(() => {
    expect(within(card).queryByRole("button", { name: /Stop|More/ })).toBeNull();
  });
});

test("Mark ready on a task not marked ready calls the API for it", async () => {
  const ready: string[] = [];
  const planned: Schemas["TaskDetail"] = { ...HELD, state: "planned", labels: [], blocked_by: [] };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/ready", ({ params, response }) => {
      ready.push(params.key);
      return response(200).json({ ...planned, state: "ready", labels: ["fact:ready"] });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={planned} />);

  fireEvent.click(await screen.findByRole("button", { name: "Mark ready" }));

  await expect.poll(() => ready).toEqual(["gh:acme/app#1"]);
});

test("an idea plans or is marked ready as it is, and does not run", async () => {
  const idea: Schemas["TaskDetail"] = {
    ...HELD,
    state: "idea",
    labels: ["fact:idea"],
    blocked_by: [],
    queue: "not_ready",
    hold: null,
    task_hold: null,
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={idea} />);

  expect(await screen.findByRole("button", { name: "Plan" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Mark ready" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
  expect(screen.getAllByText("Idea").length).toBeGreaterThan(0);
});

test("a task with a planning run open shows Planning and opens its chat", async () => {
  const run = {
    id: "p1",
    status: "waiting" as const,
    outcome: null,
    created_at: "2026-12-01T09:00:00Z",
  };
  const planning: Schemas["TaskDetail"] = {
    ...HELD,
    state: "running",
    labels: ["fact:idea"],
    blocked_by: [],
    queue: "running",
    hold: null,
    task_hold: null,
    last_run: { ...run, trigger: "plan" },
    runs: [{ ...runDetail({ id: "p1", status: "waiting" }), trigger: "plan" }],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={planning} />);

  expect(await screen.findByRole("link", { name: "Open chat" })).toBeInTheDocument();
  expect(screen.getAllByText("Planning").length).toBeGreaterThan(0);
});

test.each([
  { trigger: "plan", links: ["Open chat", "Open the run"] },
  { trigger: "manual", links: ["Open the run"] },
])("a task with a $trigger run going offers $links", async ({ trigger, links }) => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  const runs = [
    { id: "r-1", status: "running", trigger, started_at: "2026-05-01T10:00:00Z", ended_at: null },
  ] as unknown as Schemas["TaskDetail"]["runs"];
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "running", runs }} />);

  const actions = await screen.findAllByRole("link", { name: /^Open (the run|chat)/ });
  expect(actions.map((link) => link.textContent)).toEqual(links);
  expect(screen.getByRole("link", { name: "Open the run" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/r-1",
  );
  expect(screen.queryByRole("button", { name: "Run now" })).not.toBeInTheDocument();
});

test("the sidebar adds up every run of the task, its unknown costs counted apart", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  const totals = {
    runs: 3,
    machine_seconds: 185,
    human_wait_seconds: 0,
    cost_usd: "2.5",
    cost_unknown_steps: 2,
  };
  // the header's wall time, which the sidebar shares: 3m 05s from start to end
  const runs = [
    { started_at: "2026-05-01T10:00:00Z", ended_at: "2026-05-01T10:03:05Z" },
  ] as unknown as Schemas["TaskDetail"]["runs"];
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "closed", totals, runs }} />);

  expect(await screen.findByLabelText("Run totals")).toHaveTextContent(
    "Runs3Run time3m 05sCost$2.50 +2 unknown",
  );
});

test("a task holding a planning draft reads Open chat and offers Discard draft, confirmed", async () => {
  const stopped = {
    ...runDetail({ id: "p1", status: "finished", outcome: "stopped" }),
    trigger: "plan" as const,
    started_at: "2026-12-01T09:00:01Z",
  };
  const drafted: Schemas["TaskDetail"] = {
    ...HELD,
    state: "idea",
    labels: ["fact:idea"],
    blocked_by: [],
    queue: "not_ready",
    hold: null,
    task_hold: null,
    runs: [stopped],
  };
  const discarded: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ params, response }) => {
      discarded.push(params.key);
      return response(200).json({ run_id: "p1", cancelled: false, deleted_branches: [] });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={drafted} />);

  expect(await screen.findByRole("button", { name: "Open chat" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Plan" })).toBeNull();
  fireEvent.click((await openMore()).getByRole("button", { name: "Discard draft" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));
  await expect.poll(() => discarded).toEqual([drafted.key]);
});
