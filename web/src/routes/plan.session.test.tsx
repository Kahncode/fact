import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { NewPlanPage, PlanPage } from "@/routes/plan";
import {
  COMPLETE,
  KEY,
  PROPOSAL,
  RUN,
  SESSION,
  STARTED,
  card,
  output,
  serve,
} from "@/routes/plan.fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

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
