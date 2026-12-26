import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

test("an open issue's fields are edited from its sidebar; the labels they show are not listed again", async () => {
  const sent: unknown[] = [];
  const open: Schemas["TaskDetail"] = {
    ...HELD,
    state: "planned",
    labels: ["fact:planned", "priority:medium", "type:epic"],
    blocked_by: [],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.patch("/api/v1/projects/{project}/tasks/{key}/labels", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json({ ...open, priority: "high" });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={open} />);

  expect(await screen.findByRole("list", { name: "Labels" })).toHaveTextContent(/^type:epic$/);
  fireEvent.change(screen.getByRole("combobox", { name: "Priority" }), {
    target: { value: "high" },
  });
  const ready = screen.getByRole("switch", { name: "Ready" });
  await expect.poll(() => sent).toHaveLength(1);
  await waitFor(() => {
    expect(ready).toBeEnabled(); // off while the first change is written
  });
  fireEvent.click(ready);

  await expect.poll(() => sent).toEqual([{ priority: "high" }, { ready: true }]);
});

test("a long list of dependencies in the sidebar opens in place", async () => {
  const keys = Array.from({ length: 14 }, (_, at) => `gh:acme/app#${String(at + 11)}`);
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(
    <TaskDetail project="acme" task={{ ...HELD, blocked_by: [], depends_on: keys }} />,
  );

  const all = await screen.findByRole("button", { name: "Show all 14" });
  const named = () => screen.getAllByRole("link", { name: /^gh:acme\/app#[12]\d$/ });
  expect(named()).toHaveLength(5);
  fireEvent.click(all);
  expect(named().map((link) => link.textContent)).toEqual(keys);
  fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
  expect(named()).toHaveLength(5);
});

test.each(["planned", "closed"] as const)(
  "a %s human task's type is read-only, its labels are not listed again and it is never ready",
  async (state) => {
    const human: Schemas["TaskDetail"] = {
      ...HELD,
      state,
      labels: ["type:human", "fact:ready", "priority:low", "ui"],
      blocked_by: [],
    };
    server.use(
      http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
        response(200).json(taskPage([])),
      ),
    );
    renderWithRouter(<TaskDetail project="acme" task={human} />);

    expect(await screen.findByRole("list", { name: "Labels" })).toHaveTextContent(/^ui$/);
    expect(screen.getByText("human")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Type" })).toBeNull();
    if (state === "closed") return; // a closed task has no switch
    const ready = screen.getByRole("switch", { name: "Ready" });
    expect(ready).toBeDisabled();
    expect(ready).not.toBeChecked();
    expect(screen.getByText(/only a person does it/)).toBeInTheDocument();
  },
);

test("a public view shows the task's actions and fields, each off with why", async () => {
  const planned: Schemas["TaskDetail"] = {
    ...HELD,
    state: "planned",
    labels: [],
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
  renderWithRouter(asReader(<TaskDetail project="acme" task={planned} />));

  for (const name of ["Plan", "Mark ready"]) {
    await expectReadOnly(await screen.findByRole("button", { name }));
  }
  // a planned task cannot run: Plan is its call to action
  expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
  await expectReadOnly(screen.getByRole("switch", { name: "Ready" }));
  for (const name of ["Priority", "Type", "Complexity"]) {
    await expectReadOnly(screen.getByRole("combobox", { name }));
  }
});
