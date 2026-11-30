import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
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
  task_hold: "needs_human",
  task_hold_detail: "",
  body: "",
  acceptance_criteria: [],
  needs: null,
  runs: [],
};

test("a task held for a person says why Run now cannot start it, and its sidebar names the person's hold", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<TaskDetail project="acme" task={HELD} />);

  const callout = await screen.findByRole("region", { name: "Needs you" });
  expect(callout).toHaveTextContent("Run now cannot start it yet: waits on #2.");
  expect(callout).not.toHaveTextContent("start it with Run now");
  expect(screen.getByRole("button", { name: "Run now" })).toBeDisabled();
  expect(within(screen.getByLabelText("About the task")).getByText(/^Held/)).toHaveTextContent(
    "Held: Needs a person · Project paused",
  );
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
