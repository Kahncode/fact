import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { PlanningChat } from "@/routes/plan";
import {
  COMPLETE,
  KEY,
  SENT,
  PROPOSAL,
  SESSION,
  TASK,
  card,
  serve,
  tooltipOf,
} from "@/routes/plan.fixtures";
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
  expect(screen.getByText("Nothing is pushed until you commit the plan.")).toBeInTheDocument();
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
  const { edits } = serve({ ...SESSION, output: { ...PROPOSAL, subject: "supersede" } });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const parent = await screen.findByRole("listitem", { name: "feat: export items as CSV" });
  fireEvent.click(within(parent).getByRole("button", { name: "Ready" }));

  await vi.waitFor(() => {
    expect(edits).toHaveLength(1);
  });
  expect(edits[0]).toEqual({
    create: [{ ...PROPOSAL.create[0], ready: true }, PROPOSAL.create[1]],
    edit: [],
    subject: "supersede",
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
  expect(screen.getByText(/still asking questions/)).toBeInTheDocument();
});

test("Commit plan waits, saying so, while the last turn's changes are saved after its reply", async () => {
  serve({ ...COMPLETE, can_commit: false, saving: true });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const commit = await screen.findByRole("button", { name: /Commit plan/ });
  expect(commit).toBeDisabled();
  expect(await tooltipOf(commit)).toMatch(/^Saving the last turn's changes/);
  expect(screen.getByRole("textbox")).toBeEnabled(); // the person has the turn back meanwhile
});

test("a complete plan lists what the commit writes, and Commit plan commits at once", async () => {
  const { calls } = serve(COMPLETE);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const writes = await screen.findByLabelText("What the commit writes");
  const values = within(writes)
    .getAllByRole("definition")
    .map((value) => value.textContent);
  expect(values).toEqual([PROPOSAL.commit_title, "1 file", "2 new: 1 planned, 1 ready"]);

  fireEvent.click(screen.getByRole("button", { name: "Commit plan 1 + 2" }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["commit"]);
  });
});

test("a human task's card says it is for a person, with no planned/ready toggle, and the commit counts it", async () => {
  const human = {
    ref: "secret",
    title: "Add the CSV bucket's secret",
    human: true,
    depends_on: ["route"],
  };
  serve({ ...COMPLETE, output: { ...PROPOSAL, create: [...PROPOSAL.create, human] } });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const writes = await screen.findByLabelText("What the commit writes");
  const humanCard = card(human.title);
  expect(humanCard).toHaveTextContent("for a person");
  expect(within(humanCard).queryByRole("button", { name: "Ready" })).toBeNull();
  expect(writes).toHaveTextContent("3 new: 1 planned, 1 ready, 1 for a person");
});

test("a plan replacing its tracker task says the commit closes it", async () => {
  serve({ ...COMPLETE, output: { ...PROPOSAL, subject: "supersede" } });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByLabelText("What the commit writes")).toHaveTextContent(
    "Closes" + KEY + " as not planned",
  );
});

test("a failed commit says why above the composer, and Commit plan retries it", async () => {
  const { calls } = serve({ ...COMPLETE, commit_error: "the plan changes src/app.py" });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByRole("alert")).toHaveTextContent("the plan changes src/app.py");
  fireEvent.click(screen.getByRole("button", { name: /Commit plan/ }));
  await vi.waitFor(() => {
    expect(calls).toEqual(["commit"]);
  });
});

test("a commit the API refuses says why above the composer", async () => {
  serve(COMPLETE);
  server.use(
    http.post("/api/v1/runs/{run_id}/session/commit", ({ response }) =>
      response.untyped(Response.json({ detail: "the step is thinking" }, { status: 409 })),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Commit plan 1 + 2" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("the step is thinking");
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

  expect(await screen.findByText("Planner is thinking")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
});
