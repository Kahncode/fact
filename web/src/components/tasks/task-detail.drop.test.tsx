import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { HELD, SCHEDULED } from "@/components/tasks/task-detail.fixtures";
import { VIEWER_HINT } from "@/lib/access";
import { openMore } from "@/test/more-actions";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

// An idea nobody asked for: the task Drop is for.
const IDEA: Schemas["TaskDetail"] = {
  ...HELD,
  state: "idea",
  labels: ["fact:idea"],
  blocked_by: [],
  depends_on: [],
  queue: "not_ready",
  hold: null,
  task_hold: null,
};

test("Drop opens a form under the header, and Enter drops the task with the note, without a dialog", async () => {
  const sent: unknown[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/drop",
      async ({ params, request, response }) => {
        sent.push([params.key, await request.json()]);
        return response(200).json({ ...IDEA, state: "closed", close_reason: "not_planned" });
      },
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={IDEA} />);

  fireEvent.click((await openMore()).getByRole("button", { name: "Drop" }));
  const form = screen.getByRole("form", { name: "Drop task" });
  const note = within(form).getByRole("textbox", { name: /^Reason/ });
  fireEvent.change(note, { target: { value: "Not worth it" } });
  fireEvent.keyDown(note, { key: "Enter" });

  await expect.poll(() => sent).toEqual([["gh:acme/app#1", { note: "Not worth it", chat: false }]]);
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => {
    expect(screen.queryByRole("form", { name: "Drop task" })).toBeNull();
  });
});

test("a drop the API refuses as not valid says which field and why", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/drop", ({ response }) =>
      response.untyped(
        HttpResponse.json(
          {
            detail: [
              {
                loc: ["body", "note"],
                msg: "String should have at most 4000 characters",
                type: "string_too_long",
                ctx: { max_length: 4000 },
              },
            ],
          },
          { status: 422 },
        ),
      ),
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={IDEA} />);

  fireEvent.click((await openMore()).getByRole("button", { name: "Drop" }));
  const form = screen.getByRole("form", { name: "Drop task" });
  fireEvent.keyDown(within(form).getByRole("textbox", { name: /^Reason/ }), { key: "Enter" });

  expect(await within(form).findByText(/note: at most 4000 characters/)).toBeInTheDocument();
});

test.each<[string, Schemas["TaskDetail"], boolean]>([
  ["an idea", IDEA, true],
  ["a planned task", { ...IDEA, state: "planned", labels: ["fact:planned"] }, true],
  [
    "a ready task",
    { ...IDEA, state: "ready", labels: ["fact:ready"], queue: "next", position: 1 },
    true,
  ],
  ["a task held for a person", HELD, false],
  ["a closed task", { ...IDEA, state: "closed", queue: null, close_reason: "completed" }, false],
  ["a scheduled task", SCHEDULED, false],
])("Drop on %s: %s", async (_case, task, offered) => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={task} />);

  await screen.findByRole("heading", { name: task.title });
  const drop = screen.queryByRole("button", { name: "Drop", hidden: true }); // behind `⋯`
  expect(drop !== null).toBe(offered);
});

test.each(["fact:acme/plan-1", "fact:acme/edit-1"])(
  "neither Drop nor Mark ready on the session task %s",
  async (key) => {
    server.use(
      http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
        response(200).json(taskPage([])),
      ),
    );
    const task = { ...IDEA, key, url: null, labels: [] };
    renderWithRouter(<TaskDetail project="acme" task={task} />);

    await screen.findByRole("heading", { name: task.title });
    expect(screen.queryByRole("button", { name: "Drop", hidden: true })).toBeNull();
    expect(screen.queryByRole("button", { name: "Mark ready", hidden: true })).toBeNull();
  },
);

test("a viewer sees Drop off with why", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(asSignedIn("read", <TaskDetail project="acme" task={IDEA} />));

  await expectReadOnly((await openMore()).getByRole("button", { name: "Drop" }), VIEWER_HINT);
});
