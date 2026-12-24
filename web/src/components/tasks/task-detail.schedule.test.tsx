import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { TaskDetail } from "@/components/tasks/task-detail";
import { SCHEDULED } from "@/components/tasks/task-detail.fixtures";
import { VIEWER_HINT } from "@/lib/access";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

test("a scheduled task's page shows its schedule, and Run now starts it though it is not due", async () => {
  const started: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.post("/api/v1/runs", async ({ request, response }) => {
      started.push((await request.json()).task_key);
      return response(201).json({
        project: "acme",
        run_id: "r-new",
        workflow_id: "wf",
        workflow_type: "standard",
      });
    }),
  );
  const { router } = renderWithRouter(<TaskDetail project="acme" task={SCHEDULED} />);

  const facts = await screen.findByLabelText("Schedule");
  expect(facts).toHaveTextContent(
    "Cron0 3 * * * UTCAt 03:00Next firein 5 hoursFile.fact/schedules/nightly.yaml",
  );
  expect(within(facts).getByRole("link", { name: ".fact/schedules/nightly.yaml" })).toHaveAttribute(
    "href",
    SCHEDULED.schedule?.file_url,
  );
  expect(screen.queryByRole("button", { name: "Mark ready" })).toBeNull(); // it is on
  expect(within(screen.getByLabelText("About the task")).queryByText("Parent")).toBeNull(); // no tracker relations

  fireEvent.click(screen.getByRole("button", { name: "Run now" }));
  // its form, under the header: Enter in its field starts with no instructions
  const field = await screen.findByRole("textbox", { name: /^Instructions for the next run/ });
  expect(field).toHaveFocus();
  fireEvent.keyDown(field, { key: "Enter" });

  await expect.poll(() => started).toEqual(["fact:acme/nightly"]);
  await expect.poll(() => router.state.location.pathname).toBe("/projects/acme/runs/r-new");
});

test.each([
  { on: true, path: "planned" },
  { on: false, path: "ready" },
])(
  "a scheduled task switched on=$on is switched by its Ready switch, and Run now",
  async ({ on, path }) => {
    const sent: string[] = [];
    const task = { ...SCHEDULED, labels: on ? [] : ["fact:planned"] };
    server.use(
      http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
        response(200).json(taskPage([])),
      ),
      http.post("/api/v1/projects/{project}/tasks/{key}/ready", ({ params, response }) => {
        sent.push(`ready ${params.key}`);
        return response(200).json(task);
      }),
      http.post("/api/v1/projects/{project}/tasks/{key}/planned", ({ params, response }) => {
        sent.push(`planned ${params.key}`);
        return response(200).json(task);
      }),
    );
    renderWithRouter(<TaskDetail project="acme" task={task} />);

    expect(screen.queryByRole("button", { name: "Mark planned" })).toBeNull();
    expect(await screen.findByRole("button", { name: "Run now" })).toBeEnabled();
    const ready = screen.getByRole("switch", { name: "Ready" });
    if (on) expect(ready).toBeChecked();
    else expect(ready).not.toBeChecked();
    fireEvent.click(ready);

    await expect.poll(() => sent).toEqual([`${path} fact:acme/nightly`]);
  },
);

test("a viewer sees a scheduled task's switch off with why", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  renderWithRouter(asSignedIn("read", <TaskDetail project="acme" task={SCHEDULED} />));

  await expectReadOnly(await screen.findByRole("switch", { name: "Ready" }), VIEWER_HINT);
});
