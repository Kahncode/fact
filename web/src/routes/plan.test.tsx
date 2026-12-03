import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { NewPlanPage, PlanPage } from "@/routes/plan";
import { runDetail, step } from "@/test/fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const KEY = "fact:acme/plan-1";
const DIFF = [
  "diff --git a/spec/12-integrations.md b/spec/12-integrations.md",
  "--- a/spec/12-integrations.md",
  "+++ b/spec/12-integrations.md",
  "@@ -1,2 +1,3 @@ Webhooks",
  "-A failed delivery is dropped.",
  "+A failed delivery retries up to 5 times,",
  "+then is parked for a person.",
].join("\n");
const RUN = runDetail({
  task_key: KEY,
  workflow_type: "plan",
  trigger: "plan",
  status: "running",
  cost_usd: "0.42",
  steps: [
    step({
      stage_id: "checkpoint",
      executor: "shell",
      status: "finished",
      ended_at: "2026-11-29T08:05:00Z",
      outputs: {
        pushed: {},
        changes: [{ repo: "acme/app", path: "spec/12-integrations.md", status: "M", diff: DIFF }],
      },
    }),
  ],
});
const TASK: Schemas["TaskDetail"] = {
  key: KEY,
  id: "plan-1",
  title: "Export items as CSV",
  state: "planned",
  blocked_by: [],
  labels: [],
  type: "feature",
  complexity: "standard",
  priority: "medium",
  depends_on: [],
  parent: null,
  sub_issues: [],
  url: null,
  failed_runs: 0,
  hold_detail: "",
  task_hold_detail: "",
  body: "Export items as CSV",
  acceptance_criteria: [],
  runs: [RUN],
};
const PROPOSAL = {
  create: [
    { ref: "parent", title: "feat: export items as CSV", labels: ["type:epic"], ready: false },
    {
      ref: "route",
      title: "feat(api): the CSV route",
      body: "## Goal\n\nThe route.",
      acceptance_criteria: ["it answers CSV"],
      parent: "parent",
      depends_on: ["parent"],
      ready: true,
    },
  ],
  edit: [],
};
const SESSION: Schemas["SessionStatus"] = {
  stage_id: "plan",
  state: "waiting",
  turns: 2,
  reply: "Here is a breakdown.",
  output: PROPOSAL,
  can_apply: false,
  plan_complete: false,
  can_commit: false,
};
const COMPLETE: Schemas["SessionStatus"] = { ...SESSION, plan_complete: true, can_commit: true };
const MESSAGES: Schemas["MessageOut"][] = [
  {
    id: 1,
    run_id: "r1",
    stage_id: "plan",
    author_type: "agent",
    author: "Plan",
    source: "session",
    body: "**Round 1**\n\n1.1 Archived items too? Recommended: no.\n1.2 Priority? Recommended: medium.",
    at: "2026-11-29T08:01:00Z",
  },
];
const OK = { run_id: "r1", human_touches: 1 };
const STARTED = {
  project: "acme",
  run_id: "r2",
  temporal_url: "",
  workflow_id: "run-2",
  workflow_type: "plan",
};

function output(output_type: string, data: Record<string, unknown>): Schemas["OutputOut"] {
  return {
    output_type,
    key: output_type,
    data,
    pushed: true,
    state: null,
    url: null,
    created_at: "2026-11-29T08:10:00Z",
    updated_at: "2026-11-29T08:10:00Z",
  };
}

/**
 * Serve the session task and its planning run (`run`), waiting for the person with `session`; record each action the
 * page posts (`commit`, `pause`, `discard` of the draft, `messages` with its text) and each edit of the proposal.
 */
function serve(session: Schemas["SessionStatus"] = SESSION, run: Schemas["RunDetail"] = RUN) {
  const calls: string[] = [];
  const edits: unknown[] = [];
  const sent: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, runs: [run] }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(MESSAGES)),
    http.put("/api/v1/runs/{run_id}/session/output", async ({ request, response }) => {
      edits.push(((await request.json()) as { output: unknown }).output);
      return response(200).json(OK);
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push((await request.json()).text);
      return response(200).json(OK);
    }),
    ...(["commit", "pause"] as const).map((action) =>
      http.post(`/api/v1/runs/{run_id}/session/${action}`, ({ response }) => {
        calls.push(action);
        return response(200).json(OK);
      }),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ response }) => {
      calls.push("discard");
      return response(200).json({ run_id: run.id, cancelled: true, deleted_branches: [] });
    }),
  );
  return { calls, edits, sent };
}

function card(title: string) {
  return within(screen.getByRole("list", { name: "Proposed tasks" })).getByRole("listitem", {
    name: title,
  });
}

async function tooltipOf(button: HTMLElement): Promise<string | null> {
  const target = button.closest<HTMLElement>("[tabindex='0']");
  if (!target) return null;
  fireEvent.focus(target);
  const tip = await screen.findByRole("tooltip");
  return tip.textContent;
}

test("the page shows the conversation, the proposal's cards and the spec's diff, and its header holds no action", async () => {
  serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Waiting for you")).toBeInTheDocument();
  expect(screen.getByLabelText("Session")).toHaveTextContent("2 turns · $0.42");
  expect(within(screen.getByRole("banner")).queryByRole("button")).not.toBeInTheDocument();
  expect(await screen.findByText(/Archived items too/)).toBeInTheDocument();
  const note = (_: string, element: Element | null) =>
    element?.tagName === "LI" && element.textContent === "▸ Edited spec/12-integrations.md +2 −1";
  expect(screen.getByText(note)).toBeInTheDocument();
  expect(card("feat(api): the CSV route").style.marginLeft).toBe("1.5rem"); // under its parent

  fireEvent.click(screen.getByRole("button", { name: "Spec 1" }));
  const file = screen.getByLabelText("spec/12-integrations.md");
  expect(file).toHaveTextContent("+then is parked for a person.");
  expect(file).not.toHaveTextContent("diff --git"); // git's headers are left out
  expect(screen.getByText("Nothing is pushed until you commit the plan.")).toBeInTheDocument();
});

test("Send posts the composer's message on Enter, and a question's recommendation is one click", async () => {
  const { sent } = serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "1.2 yes" }));
  const composer = screen.getByRole("textbox", { name: "Message" });
  expect(composer).toHaveValue("1.2 yes");
  fireEvent.change(composer, { target: { value: "1.1 no, include them\n1.2 yes" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  await vi.waitFor(() => {
    expect(sent).toEqual(["1.1 no, include them\n1.2 yes"]);
  });
  await vi.waitFor(() => {
    expect(composer).toHaveValue("");
  });

  fireEvent.click(screen.getByRole("button", { name: "Take every recommendation" }));
  await vi.waitFor(() => {
    expect(sent).toHaveLength(2);
  });
  expect(sent[1]).toBe("Yes to every recommendation (1.1, 1.2).");
});

test("the planned/ready toggle stores the whole proposal, what becomes of the session's task included", async () => {
  const { edits } = serve({ ...SESSION, output: { ...PROPOSAL, subject: "supersede" } });
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const parent = await screen.findByRole("listitem", { name: "feat: export items as CSV" });
  fireEvent.click(within(parent).getByRole("button", { name: "Ready" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect(edits[0]).toEqual({
    create: [{ ...PROPOSAL.create[0], ready: true }, PROPOSAL.create[1]],
    edit: [],
    subject: "supersede",
  });
});

test("editing a card sends its new title, body and criteria", async () => {
  const { edits } = serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const route = await screen.findByRole("listitem", { name: "feat(api): the CSV route" });
  fireEvent.click(within(route).getByRole("button", { name: "Details" }));
  fireEvent.click(within(route).getByRole("button", { name: "Edit" }));
  fireEvent.change(within(route).getByRole("textbox", { name: "Title" }), {
    target: { value: "feat(api): the CSV export route" },
  });
  fireEvent.change(within(route).getByRole("textbox", { name: /Acceptance criteria/ }), {
    target: { value: "it answers CSV\nit streams large exports" },
  });
  fireEvent.click(within(route).getByRole("button", { name: "Save" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect((edits[0] as typeof PROPOSAL).create[1]).toEqual({
    ...PROPOSAL.create[1],
    title: "feat(api): the CSV export route",
    acceptance_criteria: ["it answers CSV", "it streams large exports"],
  });
});

test("editing an existing task's title leaves its body and criteria to its tracker", async () => {
  const { edits } = serve({ ...SESSION, output: { create: [], edit: [{ key: "gh:acme/app#4" }] } });
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const edited = await screen.findByRole("listitem", { name: TASK.title });
  fireEvent.click(within(edited).getByRole("button", { name: "Details" }));
  fireEvent.click(within(edited).getByRole("button", { name: "Edit" }));
  fireEvent.change(within(edited).getByRole("textbox", { name: "Title" }), {
    target: { value: "Export items as CSV and JSON" },
  });
  fireEvent.click(within(edited).getByRole("button", { name: "Save" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect(edits[0]).toEqual({
    create: [],
    edit: [{ key: "gh:acme/app#4", title: "Export items as CSV and JSON" }],
  });
});

test("Commit plan stays off, saying why, until the planner says its plan is complete", async () => {
  serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const commit = await screen.findByRole("button", { name: /Commit plan/ });
  expect(commit).toBeDisabled();
  expect(await tooltipOf(commit)).toBe("The planner has not finished its plan");
  expect(screen.getByText(/still asking questions/)).toBeInTheDocument();
});

test("Commit plan opens the writes in order; its Commit plan commits, and a failure says why in the dialog", async () => {
  const { calls } = serve({ ...COMPLETE, commit_error: "the plan changes src/app.py" });
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Commit plan 1 + 2" }));
  const dialog = screen.getByRole("dialog", { name: "Commit plan" });
  const writes = within(dialog)
    .getAllByRole("listitem")
    .map((item) => item.textContent);
  expect(writes).toEqual([
    "1Push the spec to the default branch: spec/12-integrations.md (+2 −1)",
    "2Create 2 tasks: 1 Planned and 1 Ready, linked by their dependencies",
    `3Close the session ${KEY} as done, pointing at the tasks it created`,
  ]);
  expect(within(dialog).getByRole("alert")).toHaveTextContent("the plan changes src/app.py");

  fireEvent.click(within(dialog).getByRole("button", { name: "Commit plan" }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["commit"]);
  });
});

test("a new message turns Commit plan off again", async () => {
  serve(COMPLETE);
  server.use(
    http.post("/api/v1/runs/{run_id}/session/messages", ({ response }) => {
      // the message starts a turn and clears plan_complete
      server.use(
        http.get("/api/v1/runs/{run_id}/session", ({ response: answer }) =>
          answer(200).json({ ...SESSION, state: "thinking" }),
        ),
      );
      return response(200).json(OK);
    }),
  );
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  await waitFor(() => {
    expect(screen.getByRole("button", { name: /Commit plan/ })).toBeEnabled();
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "One more thing" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(await screen.findByText("Planner is thinking")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
});

test("Discard asks first, naming what it deletes; Pause pauses and goes back to the Tasks tab", async () => {
  const { calls } = serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Discard" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  expect(confirm).toHaveTextContent("work branch");
  expect(calls).toEqual([]);
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["discard"]);
  });

  fireEvent.click(screen.getByRole("button", { name: "Spec 1" }));
  fireEvent.click(screen.getByRole("button", { name: "Pause" }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["discard", "pause"]);
  });
  expect(await screen.findByRole("button", { name: "Tasks 2" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("a stopped session's draft opens with its proposal, Resume planning and Discard draft", async () => {
  const stopped = {
    ...RUN,
    status: "finished",
    outcome: "stopped",
    started_at: "2026-11-29T08:00:01Z",
    outputs: [output("proposal", PROPOSAL)],
  };
  const { calls } = serve(SESSION, stopped);
  const plans: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      plans.push(params.key);
      return response(201).json({ key: KEY, run: STARTED });
    }),
  );
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Draft saved", { selector: "span" })).toBeInTheDocument();
  expect(
    await screen.findByRole("listitem", { name: "feat(api): the CSV route" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "Message" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Discard draft" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Discard this draft?" })).getByRole("button", {
      name: "Cancel",
    }),
  );
  expect(calls).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Resume planning" }));
  await vi.waitFor(() => {
    expect(plans).toEqual([KEY]);
  });
});

test("a discarded session offers only Plan", async () => {
  const discarded = {
    ...RUN,
    status: "finished",
    outcome: "stopped",
    started_at: "2026-11-29T08:00:01Z",
    outputs: [{ ...output("proposal", PROPOSAL), state: "discarded" }],
  };
  serve(SESSION, discarded);
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Discarded", { selector: "span" })).toBeInTheDocument(); // the header's state
  expect(await screen.findByRole("button", { name: "Plan" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Resume planning" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Discard draft" })).not.toBeInTheDocument();
});

test("a committed session links the tasks it created, and Continue opens the new session", async () => {
  const committed = {
    ...RUN,
    status: "finished",
    outcome: "succeeded",
    outputs: [
      output("proposal", PROPOSAL),
      output("tasks", {
        created: { parent: "gh:acme/app#10", route: "gh:acme/app#11" },
        edited: [],
      }),
    ],
  };
  serve(SESSION, committed);
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ response }) =>
      response(201).json({ key: "fact:acme/plan-2", run: STARTED }),
    ),
  );
  const { router } = renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(
    await within(
      await screen.findByRole("listitem", { name: "feat(api): the CSV route" }),
    ).findByRole("link", {
      name: "gh:acme/app#11",
    }),
  ).toHaveAttribute("href", "/projects/acme/tasks/gh%3Aacme%2Fapp%2311");
  expect(
    within(card("feat(api): the CSV route")).getByRole("button", { name: "Ready" }),
  ).toBeDisabled();
  expect(screen.getByRole("link", { name: "New task" })).toHaveAttribute(
    "href",
    "/projects/acme/plan",
  );
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await vi.waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/tasks/fact%3Aacme%2Fplan-2/plan");
  });
});

test("a public view shows the planning's actions, each off with why", async () => {
  serve(COMPLETE);
  renderWithRouter(asReader(<PlanPage project="acme" taskKey={KEY} />));

  await screen.findByText(/Archived items too/);
  const route = card("feat(api): the CSV route");
  fireEvent.click(within(route).getByRole("button", { name: "Details" }));
  for (const button of [
    screen.getByRole("button", { name: "Discard" }),
    screen.getByRole("button", { name: "Pause" }),
    screen.getByRole("button", { name: "Send" }),
    screen.getByRole("button", { name: /Commit plan/ }),
    screen.getByRole("button", { name: "Take every recommendation" }),
    within(route).getByRole("button", { name: "Edit" }),
    within(route).getByRole("button", { name: "Remove" }),
    within(route).getByRole("button", { name: "Ready" }),
  ]) {
    await expectReadOnly(button);
  }
  await expectReadOnly(screen.getByRole("textbox", { name: "Message" }));
});

test("a new session's page creates nothing until its first Send, which opens the session's page", async () => {
  const started: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      started.push((await request.json()).message);
      return response(201).json({ key: KEY, run: STARTED });
    }),
  );
  const { router } = renderWithRouter(<NewPlanPage project="acme" />);

  expect(await screen.findByRole("button", { name: /Commit plan/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Export items as CSV" },
  });
  expect(started).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await vi.waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/tasks/fact%3Aacme%2Fplan-1/plan");
  });
  expect(started).toEqual(["Export items as CSV"]);
});
