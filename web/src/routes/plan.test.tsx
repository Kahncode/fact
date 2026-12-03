import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { PlanPage } from "@/routes/plan";
import { runDetail, step } from "@/test/fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const KEY = "fact:acme/plan-1";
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
        landed: [
          {
            repo: "acme/app",
            head: "abc1234",
            commits: [{ sha: "abc1234", subject: "docs(spec): CSV export" }],
            diff: "+export as CSV",
          },
        ],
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
  can_apply: true,
  plan_complete: false,
  can_commit: false,
};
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

/** Serve the session task, its planning run waiting for the person with `session`, and record each edit of the output. */
function serve(session: Schemas["SessionStatus"] = SESSION) {
  const edits: unknown[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) => response(200).json(TASK)),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(RUN)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(MESSAGES)),
    http.put("/api/v1/runs/{run_id}/session/output", async ({ request, response }) => {
      edits.push(((await request.json()) as { output: unknown }).output);
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  return edits;
}

function card(title: string) {
  return within(screen.getByRole("list", { name: "Proposed tasks" })).getByRole("listitem", {
    name: title,
  });
}

test("the view shows the conversation, the proposal tree, the pushes and the session's header", async () => {
  serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(await screen.findByText("waiting for you")).toBeInTheDocument();
  expect(screen.getByText("$0.42")).toBeInTheDocument();
  expect(await screen.findByText(/Archived items too/)).toBeInTheDocument();
  expect(screen.getByText(/Pushed 1 commit to/)).toBeInTheDocument();
  expect(card("feat(api): the CSV route").style.marginLeft).toBe("1.5rem"); // under its parent
  expect(screen.getByRole("button", { name: /Create 2/ })).toBeEnabled();

  fireEvent.click(screen.getByRole("button", { name: "Spec" }));
  expect(screen.getByRole("listitem", { name: "acme/app at abc1234" })).toHaveTextContent(
    "docs(spec): CSV export",
  );
});

test("Send posts the composer's message, and a question's recommendation is one click", async () => {
  serve();
  const sent: string[] = [];
  server.use(
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push((await request.json()).text);
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "1.2 yes" }));
  const composer = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(composer, { target: { value: "1.1 no, include them\n1.2 yes" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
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

test("the planned/ready toggle sends the whole proposal with the task marked ready", async () => {
  const edits = serve();
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const parent = await screen.findByRole("listitem", { name: "feat: export items as CSV" });
  fireEvent.click(within(parent).getByRole("button", { name: "Ready" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect(edits[0]).toEqual({
    create: [{ ...PROPOSAL.create[0], ready: true }, PROPOSAL.create[1]],
    edit: [],
  });
});

test("editing a card sends its new title, body and criteria", async () => {
  const edits = serve();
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
  const edits = serve({ ...SESSION, output: { create: [], edit: [{ key: "gh:acme/app#4" }] } });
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

test("once the run finished, the Tasks tab lists what its Applies wrote", async () => {
  serve();
  const finished = {
    ...RUN,
    status: "finished",
    outputs: [
      {
        output_type: "tasks",
        key: "tasks",
        data: { created: { route: "gh:acme/app#11" }, edited: [] },
        pushed: true,
        state: null,
        url: null,
        created_at: "2026-11-29T08:10:00Z",
        updated_at: "2026-11-29T08:10:00Z",
      },
    ],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, runs: [{ ...RUN, status: "finished" }] }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(finished)),
  );
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  expect(await screen.findByRole("link", { name: "gh:acme/app#11" })).toHaveAttribute(
    "href",
    "/projects/acme/tasks/gh%3Aacme%2Fapp%2311",
  );
});

test("Apply writes the proposal; the tasks it created show their keys and count as updates", async () => {
  serve();
  const applied = vi.fn();
  server.use(
    http.post("/api/v1/runs/{run_id}/session/apply", ({ response }) => {
      applied();
      server.use(
        http.get("/api/v1/runs/{run_id}/session", ({ response: answer }) =>
          answer(200).json({
            ...SESSION,
            applied: {
              created: { parent: "gh:acme/app#10", route: "gh:acme/app#11" },
              edited: [],
            },
          }),
        ),
      );
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: /Create 2/ }));

  expect(await screen.findByRole("button", { name: /Update 2/ })).toBeInTheDocument();
  expect(applied).toHaveBeenCalledOnce();
  expect(
    within(card("feat(api): the CSV route")).getByRole("link", {
      name: "gh:acme/app#11",
    }),
  ).toHaveAttribute("href", "/projects/acme/tasks/gh%3Aacme%2Fapp%2311");
});

test("while the planner thinks, the proposal cannot change", async () => {
  serve({ ...SESSION, state: "thinking" });
  renderWithRouter(<PlanPage project="acme" taskKey={KEY} />);

  const parent = await screen.findByRole("listitem", { name: "feat: export items as CSV" });
  expect(within(parent).getByRole("button", { name: "Ready" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /Create 2/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
});

test("a public view shows the planning's actions, each off with why", async () => {
  serve();
  renderWithRouter(asReader(<PlanPage project="acme" taskKey={KEY} />));

  await screen.findByText(/Archived items too/);
  const route = card("feat(api): the CSV route");
  fireEvent.click(within(route).getByRole("button", { name: "Details" }));
  for (const button of [
    screen.getByRole("button", { name: "Finish" }),
    screen.getByRole("button", { name: /Create 2/ }),
    screen.getByRole("button", { name: "Take every recommendation" }),
    screen.getByRole("button", { name: "Send" }),
    within(route).getByRole("button", { name: "Edit" }),
    within(route).getByRole("button", { name: "Remove" }),
    within(route).getByRole("button", { name: "Ready" }),
  ]) {
    await expectReadOnly(button);
  }
  await expectReadOnly(screen.getByRole("textbox", { name: "Message" }));
});
