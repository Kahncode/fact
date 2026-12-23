import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { PlanningChat } from "@/routes/plan";
import {
  COMMITTING,
  COMPLETE,
  KEY,
  MERGE,
  OPENED,
  PR_URL,
  RUN,
  SENT,
  PROPOSAL,
  SESSION,
  TASK,
  TASKS,
  card,
  output,
  serve,
  tooltipOf,
} from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("the page shows the conversation, the proposal's cards and the spec's diff, and its header holds no action", async () => {
  serve();
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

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
  // the tab starts with the commit's subject
  expect(screen.getByRole("heading", { name: PROPOSAL.commit_title })).toBeInTheDocument();
});

test("Send posts the composer's message on Enter, and a question's recommendation is one click", async () => {
  const { sent } = serve();
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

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

  // the composer empties at once, but the button stays pending until the first message's POST answers
  const takeAll = screen.getByRole("button", { name: "Take every recommendation" });
  await vi.waitFor(() => {
    expect(takeAll).toBeEnabled();
  });
  fireEvent.click(takeAll);
  await vi.waitFor(() => {
    expect(sent).toHaveLength(2);
  });
  expect(sent[1]).toBe("Yes to every recommendation (1.1, 1.2).");
});

test("the planned/ready toggle stores the whole proposal, what becomes of the session's task included", async () => {
  const { edits } = serve({ ...SESSION, output: { ...PROPOSAL, subject: "replaced" } });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const parent = await screen.findByRole("listitem", { name: "feat: export items as CSV" });
  fireEvent.click(within(parent).getByRole("button", { name: "Ready" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect(edits[0]).toEqual({
    create: [{ ...PROPOSAL.create[0], ready: true }, PROPOSAL.create[1]],
    edit: [],
    subject: "replaced",
    commit_title: PROPOSAL.commit_title,
  });
});

test("editing a card sends its new title, body and criteria", async () => {
  const { edits } = serve();
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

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
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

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
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const commit = await screen.findByRole("button", { name: /Commit plan/ });
  expect(commit).toBeDisabled();
  expect(await tooltipOf(commit)).toBe("The planner has not finished its plan");
});

test("Commit plan waits, saying so, while the last turn's changes are saved after its reply", async () => {
  serve({ ...COMPLETE, can_commit: false, saving: true });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const commit = await screen.findByRole("button", { name: /Commit plan/ });
  expect(commit).toBeDisabled();
  expect(await tooltipOf(commit)).toMatch(/^Saving the last turn's changes/);
  expect(screen.getByRole("textbox")).toBeEnabled(); // the person has the turn back meanwhile
});

test("a human task's card says it is for a person, with no planned/ready toggle", async () => {
  const human = {
    ref: "secret",
    title: "Add the CSV bucket's secret",
    human: true,
    depends_on: ["route"],
  };
  serve({ ...COMPLETE, output: { ...PROPOSAL, create: [...PROPOSAL.create, human] } });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  await screen.findByRole("list", { name: "Proposed tasks" });
  const humanCard = card(human.title);
  expect(humanCard).toHaveTextContent("for a person");
  expect(within(humanCard).queryByRole("button", { name: "Ready" })).toBeNull();
});

test("while Commit plan runs, its steps show in the conversation and the composer is off", async () => {
  serve({ ...COMPLETE, state: "committing", action: COMMITTING });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const row = await screen.findByRole("listitem", { name: "Committing the plan" });
  expect(within(row).getByRole("link", { name: "Opened #12" })).toHaveAttribute("href", PR_URL);
  expect(row).toHaveTextContent("Merge once GitHub's rules allow it"); // running: what it does, its seconds
  expect(row).toHaveTextContent("Write the tasks"); // to come
  // while it runs, the composer stays with its field and buttons off
  expect(screen.getByRole("textbox", { name: "Message" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
});

test("a failed commit says why in its row, keeps Commit plan off, and Try again commits the same plan", async () => {
  const failed = {
    ...COMMITTING,
    ended_at: "2026-11-29T08:12:00Z",
    steps: [
      ...OPENED,
      { ...MERGE, state: "failed" as const, error: "The check docs failed on PR #12" },
      TASKS,
    ],
  };
  const { calls } = serve({
    ...COMPLETE,
    commit_error: "Commit plan failed: docs",
    action: failed,
  });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const row = await screen.findByRole("listitem", { name: "The plan was not committed" });
  expect(row).toHaveTextContent("The check docs failed on PR #12");
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
  fireEvent.click(within(row).getByRole("button", { name: "Try again" }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["commit"]);
  });
});

test("a commit's steps read again from its run once the page reloads after it ended", async () => {
  const done = {
    ...COMMITTING,
    ended_at: "2026-11-29T08:12:00Z",
    steps: [
      ...OPENED,
      { ...MERGE, state: "passed" as const, result: "merged #12", url: PR_URL },
      { ...TASKS, state: "passed" as const, result: "created gh:acme/app#41" },
    ],
  };
  const finished = runDetail({
    ...RUN,
    status: "finished",
    outcome: "succeeded",
    outputs: [
      output("action", done),
      output("proposal", PROPOSAL),
      output("tasks", { created: { route: "gh:acme/app#41" } }),
    ],
  });
  serve(SESSION, finished);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const row = await screen.findByRole("listitem", { name: "Plan committed" });
  expect(within(row).getByRole("link", { name: "Merged #12" })).toHaveAttribute("href", PR_URL);
  expect(within(row).getByRole("list", { name: "Tasks created" })).toHaveTextContent(
    "feat(api): the CSV route",
  );
  expect(screen.getByRole("textbox", { name: "Message" })).toHaveAttribute(
    "placeholder",
    "Ask for a follow-up…",
  );
  expect(screen.getByRole("button", { name: "New chat" })).toBeInTheDocument();
});

test("a commit the API refuses says why in the conversation", async () => {
  serve(COMPLETE);
  server.use(
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) =>
      response.untyped(Response.json({ detail: "the step is thinking" }, { status: 409 })),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Commit plan 1 + 2" }));
  const row = await screen.findByRole("listitem", { name: "The plan was not committed" });
  expect(row).toHaveTextContent("the step is thinking");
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
      return response(200).json(SENT);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  await waitFor(() => {
    expect(screen.getByRole("button", { name: /Commit plan/ })).toBeEnabled();
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "One more thing" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(await screen.findByText("Thinking", { selector: "[role=status] *" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
});
