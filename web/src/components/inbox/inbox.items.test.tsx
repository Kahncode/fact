import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenInbox, STEP, reads, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification, runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("a failed run only informs: its failed step, no new run, no dismiss, and read it leaves", async () => {
  const failed = notification({
    id: 2,
    notification_type: "run_failed",
    informs: true,
    gate_id: null,
    severity: "error",
    title: "gh:Kahncode/fact#30 failed",
    dedupe_key: "r1:run_failed",
    created_at: new Date().toISOString(),
  });
  serve([failed]);
  const steps = [
    runDetail({}).steps,
    { ...STEP, id: "s1", outcome: "passed" as const },
    { ...STEP, id: "s2", outcome: "failed_checks" as const },
  ].flat();
  const read: number[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({ steps }))),
    http.post("/api/v1/notifications/{notification_id}/read", ({ params, response }) => {
      read.push(Number(params.notification_id));
      // it only informs: the API resolves it as it is read
      Object.assign(failed, {
        read_at: "2026-11-29T10:00:00Z",
        resolved_at: "2026-11-29T10:00:00Z",
      });
      return response(200).json({ ...failed });
    }),
  );
  renderWithRouter(<OpenInbox />);

  // the first item opens by itself on a wide window
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(await within(pane).findByRole("link", { name: /^Run/ })).toHaveAttribute(
    "href",
    "/projects/demo/runs/r1?step=s2",
  );
  expect(within(pane).queryByRole("region", { name: "Needs you" })).toBeNull(); // it asks nothing
  expect(within(pane).queryByRole("button", { name: /Run/ })).toBeNull(); // the scheduler retries it
  expect(within(pane).queryByRole("button", { name: /Resolve|Undo/ })).toBeNull();
  await expect.poll(() => read).toContain(2); // opened is read, and the API resolves it
  // it left the list, but stays open to be read until another is opened
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.getByRole("complementary", { name: "Inbox item" })).toBeInTheDocument();
});

test("a row keeps its task's title while the tasks of a changed list are read", async () => {
  const failed = notification({
    id: 2,
    notification_type: "run_failed",
    informs: true,
    gate_id: null,
    task_key: "gh:Kahncode/fact#31",
    title: "gh:Kahncode/fact#31 failed",
    dedupe_key: "r2:run_failed",
    created_at: new Date().toISOString(),
  });
  serve([notification({ id: 1, created_at: new Date().toISOString() }), failed]);
  let asked = 0;
  let titlesShown: () => void = () => undefined;
  const titled = new Promise<void>((resolve) => (titlesShown = resolve));
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ request }) => {
      // both rows' tasks are answered; those of the list without the failed run never are
      if (new URL(request.url).searchParams.getAll("key").length > 1) return undefined;
      asked += 1;
      return new Promise<never>(() => undefined);
    }),
    http.post("/api/v1/notifications/{notification_id}/read", async ({ response }) => {
      await titled; // the list changes only once the titles were read
      Object.assign(failed, { resolved_at: "2026-11-29T10:00:00Z" }); // the API resolves it as it is read
      return response(200).json({ ...failed });
    }),
  );
  renderWithRouter(<OpenInbox item={2} />);

  const list = await unresolvedList();
  await within(list).findByRole("button", { name: /Plan the login/ });
  titlesShown();
  await expect.poll(() => within(list).getAllByRole("button").length).toBe(1);
  await expect.poll(() => asked).toBeGreaterThan(0);
  expect(within(list).getByRole("button")).toHaveTextContent("Plan the login");
});

test("a scrubbed secret only informs: its type and where, no answer, and read it leaves", async () => {
  const scrubbed = notification({
    id: 3,
    notification_type: "secret_scrubbed",
    informs: true,
    gate_id: null,
    severity: "error",
    title: "A secret was scrubbed from the PR body on Kahncode/fact#7",
    body: "fact posted the PR body on Kahncode/fact#7 with `[scrubbed]` where a secret was.",
    dedupe_key: "r1:secret_scrubbed:s1",
    step_id: "s1",
    created_at: new Date().toISOString(),
  });
  serve([scrubbed]);
  const steps = [
    { ...STEP, id: "s1", stage_id: "implement" },
    { ...STEP, id: "s2", stage_id: "checks" },
  ];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({ steps }))),
  );
  renderWithRouter(<OpenInbox />);

  const row = await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ });
  expect(within(row).getByText(/Secret scrubbed/)).toBeInTheDocument();
  fireEvent.click(row);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(await within(pane).findByText(/where a secret was/)).toBeInTheDocument();
  expect(within(pane).queryByRole("region", { name: "Needs you" })).toBeNull(); // it asks nothing
  const link = within(pane).getByRole("link", { name: /^Run/ });
  await expect.poll(() => link.getAttribute("href")).toContain("step=s1"); // the step that posted
  // the pane names that step's stage, the link where the run stands
  expect(within(pane).getByText(/^· implement/i)).toBeInTheDocument();
  expect(link).toHaveTextContent(/at checks/i);
  await expect.poll(() => reads).toContain(3); // opened is read, and the API resolves it
});

test("one row per task: its title, what its newest item needs, its priority; the pane shows the task", async () => {
  serve([
    notification({
      id: 3,
      notification_type: "prs_ready",
      severity: "info",
      title: "gh:Kahncode/fact#30: PR #31 is ready for your review",
      link: "https://github.com/Kahncode/fact/pull/31",
      body: "https://github.com/Kahncode/fact/pull/31",
      created_at: new Date().toISOString(),
    }),
    notification({ id: 2, created_at: new Date(Date.now() - 60_000).toISOString() }),
    notification({
      id: 1,
      notification_type: "error",
      task_key: null,
      run_id: null,
      title: "Could not load demo's workflows",
      created_at: new Date(Date.now() - 120_000).toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox />);

  const list = await unresolvedList();
  const rows = await within(list).findAllByRole("button");
  expect(rows.map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^Plan the loginReview · PR #31 waits for your reviewhigh/),
    expect.stringMatching(/^Could not load demo's workflowsError · /), // a factory item: no task, no priority
  ]);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  const about = within(pane).getByRole("region", { name: "Task" });
  expect(await within(about).findByText("The plan.")).toBeInTheDocument();
});
