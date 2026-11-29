import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TasksList } from "@/components/tasks/tasks-list";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function task(fields: Partial<Schemas["TaskOut"]>): Schemas["TaskOut"] {
  return {
    key: "gh:acme/app#1",
    id: "1",
    title: "Ready task",
    state: "ready",
    blocked_by: [],
    labels: ["fact:ready"],
    type: "feature",
    complexity: "standard",
    priority: "medium",
    depends_on: [],
    parent: null,
    sub_issues: [],
    url: "https://github.com/acme/app/issues/1",
    last_run: null,
    ...fields,
  };
}

const READY = task({});
const BLOCKED = task({
  key: "gh:acme/app#2",
  id: "2",
  title: "Blocked task",
  state: "blocked",
  blocked_by: ["gh:acme/app#3"],
  depends_on: ["gh:acme/app#3"],
});
const PLANNED = task({
  key: "gh:acme/app#3",
  id: "3",
  title: "Planned task",
  state: "planned",
  labels: ["fact:planned"],
});

function serve(calls: { starts: unknown[]; ready: string[] }) {
  server.use(
    http.get("/api/v1/projects/{name}", ({ response }) =>
      response.untyped(new Response(null, { status: 404 })),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json([PLANNED, BLOCKED, READY]),
    ),
    http.post("/api/v1/runs/start", async ({ request, response }) => {
      calls.starts.push(await request.json());
      return response(201).json({
        run_id: "r9",
        workflow_id: "run-gh-acme-app-1-1",
        workflow_type: "standard",
        project: "acme",
        temporal_url: "http://temporal/run-gh-acme-app-1-1",
      });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/ready", ({ params, response }) => {
      calls.ready.push(params.key);
      return response(200).json({ ...PLANNED, state: "ready", labels: ["fact:ready"] });
    }),
  );
}

async function row(title: string) {
  return (await screen.findByText(title)).closest("tr") as HTMLElement;
}

test("Run now is off for a blocked task and starts a run of a ready one, opening its page", async () => {
  const calls = { starts: [] as unknown[], ready: [] as string[] };
  serve(calls);
  const { router } = renderWithRouter(
    <TasksList project="acme" search={{}} onSearchChange={() => undefined} />,
  );

  expect(within(await row("Blocked task")).getByRole("button", { name: "Run now" })).toBeDisabled();
  expect(within(await row("Planned task")).getByRole("button", { name: "Run now" })).toBeDisabled();
  fireEvent.click(within(await row("Ready task")).getByRole("button", { name: "Run now" }));

  await expect.poll(() => router.state.location.pathname).toBe("/acme/runs/r9");
  expect(calls.starts).toEqual([
    { task_key: "gh:acme/app#1", project: "acme", override_deps: false, scheduled: false },
  ]);
});

test("Mark ready calls the API for a task not marked ready, and only for it", async () => {
  const calls = { starts: [] as unknown[], ready: [] as string[] };
  serve(calls);
  renderWithRouter(<TasksList project="acme" search={{}} onSearchChange={() => undefined} />);

  expect(within(await row("Ready task")).queryByRole("button", { name: "Mark ready" })).toBeNull();
  fireEvent.click(within(await row("Planned task")).getByRole("button", { name: "Mark ready" }));

  await expect.poll(() => calls.ready).toEqual(["gh:acme/app#3"]);
});
