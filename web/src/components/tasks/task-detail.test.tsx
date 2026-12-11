import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { runDetail } from "@/test/fixtures";
import { VIEWER_HINT } from "@/lib/access";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Held for a human in a paused project, and waiting on #2: the scheduler reports the project's hold first.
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

// A scheduled task, switched on, waiting for its next fire.
const SCHEDULED: Schemas["TaskDetail"] = {
  ...HELD,
  key: "fact:acme/nightly",
  id: "nightly",
  url: null,
  state: "planned", // not due until its next fire
  labels: [],
  blocked_by: [],
  depends_on: [],
  queue: "not_ready",
  hold: null,
  task_hold: null,
  schedule: {
    cron: "0 3 * * *",
    next_fire: new Date(Date.now() + 5 * 3_600_000).toISOString(), // in 5 hours, at load
    next_fire_from: "temporal",
    file: ".fact/schedules/nightly.yaml",
    file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
  },
};

test("a task held for a human is Done from its Needs you card, not with Run now", async () => {
  let released: string | undefined;
  let sent: unknown;
  let answer: () => void = () => undefined;
  const answered = new Promise<void>((resolve) => {
    answer = resolve;
  });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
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
  expect(screen.getByRole("button", { name: "Run now" })).toBeDisabled();
  // the hint is Run now's tooltip only, never a line under it
  expect(screen.queryByText(/requires your input/)).not.toBeInTheDocument();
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
    notification_type: "gate_waiting",
    title: "gh:acme/app#1 waits for you at gate needs_human-1",
    body: "Ship the plan?\n\nApprove or reject it in the inbox.",
    task_key: "gh:acme/app#1",
    link: null,
    gate_id: "needs_human-1",
    human_need: "instruction" as const,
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
  expect(card).toHaveTextContent(/^Needs instruction\. The agent has a question\.Ship the plan\?/);
  expect(card).not.toHaveTextContent("inbox");
  // the run is open: Answer or Stop it, never Approve or Reject
  expect(within(card).getByRole("button", { name: "Stop" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
  const answer = within(card).getByRole("button", { name: "Answer" });
  expect(answer).toBeDisabled(); // an answer says something
  fireEvent.change(within(card).getByLabelText("Your answer"), { target: { value: "go" } });
  fireEvent.click(answer);
  await waitFor(() => {
    expect(answered).toEqual({ gate: "needs_human-1", decision: "approve", note: "go" });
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

test("an idea plans, and is never marked ready nor run", async () => {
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
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<TaskDetail project="acme" task={idea} />);

  expect(await screen.findByRole("button", { name: "Plan" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Mark ready" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
  expect(screen.getAllByText("Idea").length).toBeGreaterThan(0);
});

test("a task with a planning run open shows Planning and opens its planning view", async () => {
  const run = { id: "p1", status: "waiting", outcome: null, created_at: "2026-12-01T09:00:00Z" };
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
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<TaskDetail project="acme" task={planning} />);

  expect(await screen.findByRole("link", { name: "Open the planning view" })).toBeInTheDocument();
  expect(screen.getAllByText("Planning").length).toBeGreaterThan(0);
});

test.each([
  { trigger: "plan", links: ["Open the planning view", "Open the run"] },
  { trigger: "manual", links: ["Open the run"] },
])("a task with a $trigger run going offers $links", async ({ trigger, links }) => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  const runs = [
    { id: "r-1", status: "running", trigger, started_at: "2026-05-01T10:00:00Z", ended_at: null },
  ] as unknown as Schemas["TaskDetail"]["runs"];
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "running", runs }} />);

  const actions = await screen.findAllByRole("link", { name: /^Open the/ });
  expect(actions.map((link) => link.textContent)).toEqual(links);
  expect(screen.getByRole("link", { name: "Open the run" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/r-1",
  );
  expect(screen.queryByRole("button", { name: "Run now" })).not.toBeInTheDocument();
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
  // the header's wall time, which the sidebar shares: 3m 05s from start to end
  const runs = [
    { started_at: "2026-05-01T10:00:00Z", ended_at: "2026-05-01T10:03:05Z" },
  ] as unknown as Schemas["TaskDetail"]["runs"];
  renderWithRouter(<TaskDetail project="acme" task={{ ...HELD, state: "closed", totals, runs }} />);

  expect(await screen.findByLabelText("Run totals")).toHaveTextContent(
    "Runs3Run time3m 05sCost$2.50 +2 unknown",
  );
});

test("a scheduled task's page shows its schedule, and Run now starts it though it is not due", async () => {
  const started: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.post("/api/v1/runs", async ({ request, response }) => {
      started.push((await request.json()).task_key);
      return response(201).json({
        project: "acme",
        run_id: "r-new",
        temporal_url: "",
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
      http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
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
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(asSignedIn("read", <TaskDetail project="acme" task={SCHEDULED} />));

  await expectReadOnly(await screen.findByRole("switch", { name: "Ready" }), VIEWER_HINT);
});

test("an open issue's fields are edited from its sidebar; the labels they show are not listed again", async () => {
  const sent: unknown[] = [];
  const open: Schemas["TaskDetail"] = {
    ...HELD,
    state: "planned",
    labels: ["fact:planned", "priority:medium", "type:epic"],
    blocked_by: [],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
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

test("a public view shows the task's actions and fields, each off with why", async () => {
  const planned: Schemas["TaskDetail"] = {
    ...HELD,
    state: "planned",
    labels: [],
    blocked_by: [],
    task_hold: null,
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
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

test("a task holding a planning draft reads Resume planning and offers Discard draft, confirmed", async () => {
  const stopped = {
    ...runDetail({ id: "p1", status: "finished", outcome: "stopped" }),
    trigger: "plan",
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
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ params, response }) => {
      discarded.push(params.key);
      return response(200).json({ run_id: "p1", cancelled: false, deleted_branches: [] });
    }),
  );
  renderWithRouter(<TaskDetail project="acme" task={drafted} />);

  expect(await screen.findByRole("button", { name: "Resume planning" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Plan" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Discard draft" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));
  await expect.poll(() => discarded).toEqual([drafted.key]);
});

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
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/drop",
      async ({ params, request, response }) => {
        sent.push([params.key, await request.json()]);
        return response(200).json({ ...IDEA, state: "closed", close_reason: "not_planned" });
      },
    ),
  );
  renderWithRouter(<TaskDetail project="acme" task={IDEA} />);

  fireEvent.click(await screen.findByRole("button", { name: "Drop" }));
  const form = screen.getByRole("form", { name: "Drop task" });
  const note = within(form).getByRole("textbox", { name: /^Reason/ });
  fireEvent.change(note, { target: { value: "Not worth it" } });
  fireEvent.keyDown(note, { key: "Enter" });

  await expect.poll(() => sent).toEqual([["gh:acme/app#1", { note: "Not worth it" }]]);
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => {
    expect(screen.queryByRole("form", { name: "Drop task" })).toBeNull();
  });
});

test("a drop the API refuses as not valid says which field and why", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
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

  fireEvent.click(await screen.findByRole("button", { name: "Drop" }));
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
  ["a planning session task", { ...IDEA, key: "fact:acme/plan-1", url: null, labels: [] }, false],
])("Drop on %s: %s", async (_case, task, offered) => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<TaskDetail project="acme" task={task} />);

  await screen.findByRole("heading", { name: task.title });
  expect(screen.queryByRole("button", { name: "Drop" }) !== null).toBe(offered);
});

test("a viewer sees Drop off with why", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(asSignedIn("read", <TaskDetail project="acme" task={IDEA} />));

  await expectReadOnly(await screen.findByRole("button", { name: "Drop" }), VIEWER_HINT);
});
