import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Held for a person in a paused project, and waiting on #2: the scheduler reports the project's hold first.
const HELD: Schemas["TaskDetail"] = {
  key: "gh:acme/app#1",
  id: "1",
  title: "Held task",
  state: "needs_human",
  blocked_by: ["gh:acme/app#2"],
  labels: ["fact:ready", "fact:needs-human"],
  type: "feature",
  complexity: "standard",
  priority: "medium",
  effective_priority: "medium",
  depends_on: ["gh:acme/app#2"],
  parent: null,
  sub_issues: [],
  url: "https://github.com/acme/app/issues/1",
  last_run: null,
  queue: "held",
  position: null,
  hold: "paused",
  hold_detail: "project acme is paused",
  failed_runs: 0,
  task_hold: "needs_human",
  task_hold_detail: "",
  body: "",
  acceptance_criteria: [],
  needs: null,
  runs: [],
};

test("a task held for a person is Done from its Needs you card, not with Run now", async () => {
  let released: string | undefined;
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.post("/api/v1/projects/{project}/tasks/{key}/release", ({ params, response }) => {
      released = params.key;
      return response(200).json({ ...HELD, state: "ready", labels: ["fact:ready"] });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={HELD} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(screen.getByRole("button", { name: "Run now" })).toBeDisabled();
  fireEvent.click(within(card).getByRole("button", { name: "Done" }));
  await waitFor(() => {
    expect(released).toBe("gh:acme/app#1");
  });
  expect(within(screen.getByLabelText("About the task")).getByText(/^Held/)).toHaveTextContent(
    "Held: Needs a person · Project paused",
  );
});

test("a task whose run asks a question is answered on the task's page, as in the inbox", async () => {
  let answered: unknown;
  const needs = {
    notification_id: 3,
    run_id: "r1",
    kind: "gate_waiting",
    title: "gh:acme/app#1 waits for you at gate approve_plan-1",
    body: "Ship the plan?\n\nApprove or reject it in the inbox.",
    task_key: "gh:acme/app#1",
    link: null,
    gate_id: "approve_plan-1",
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({}))),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      answered = { gate: params.gate_id, ...(await request.json()) };
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "running", needs }} />);

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent("Ship the plan?");
  expect(card).not.toHaveTextContent("inbox");
  fireEvent.change(within(card).getByLabelText("Reply"), { target: { value: "go" } });
  fireEvent.click(within(card).getByRole("button", { name: "Approve" }));
  await waitFor(() => {
    expect(answered).toEqual({ gate: "approve_plan-1", decision: "approve", note: "go" });
  });
});

test("Mark ready on a task not marked ready calls the API for it", async () => {
  const ready: string[] = [];
  const planned: Schemas["TaskDetail"] = { ...HELD, state: "planned", labels: [], blocked_by: [] };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.post("/api/v1/projects/{project}/tasks/{key}/ready", ({ params, response }) => {
      ready.push(params.key);
      return response(200).json({ ...planned, state: "ready", labels: ["fact:ready"] });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={planned} />);

  fireEvent.click(await screen.findByRole("button", { name: "Mark ready" }));

  await expect.poll(() => ready).toEqual(["gh:acme/app#1"]);
});

test("the sidebar adds up every run of the task, its unknown costs counted apart", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  const totals = {
    runs: 3,
    machine_seconds: 185,
    human_wait_seconds: 0,
    cost_usd: "2.5",
    cost_unknown_steps: 2,
  };
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "closed", totals }} />);

  expect(await screen.findByLabelText("Run totals")).toHaveTextContent(
    "Runs3Machine time3m 05sCost$2.50 +2 unknown",
  );
});
