import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { HttpResponse } from "msw";
import { beforeAll, expect, test, vi } from "vitest";

import { LIMITS } from "@/api/limits";
import { PlanningChat } from "@/routes/plan";
import { COMPLETE, KEY, PROPOSAL, RUN, SESSION, serve } from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// How a chat on a task ends (docs/spec/planning-sessions.md): with an answer the person sends in one click, through
// the routes the task's card uses, or with a plan whose button reads Update task when it only updates the chat's task.

const NO_SPEC = runDetail({ ...RUN, steps: [] }); // the session changed no spec file

// The first render of the chat in a process is about three times slower than the next ones (nothing is compiled yet, no
// request was answered), near a `findBy`'s one second on an idle machine and past it on a busy one: pay for it here,
// once, so no test's own wait does, whichever runs first.
beforeAll(async () => {
  serve(COMPLETE, NO_SPEC);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  await screen.findByRole("button", { name: /Commit plan/ }, { timeout: 9000 });
  cleanup();
  server.resetHandlers();
});

test("a plan that only updates the chat's own task commits with Update task", async () => {
  const update = { create: [], edit: [{ key: KEY, ready: true }], subject: "updated" };
  serve({ ...COMPLETE, output: update }, NO_SPEC);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByRole("button", { name: /Update task/ })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull();
});

test("the planner's Reschedule sends the instructions as edited, and shows as a row of the conversation", async () => {
  const answer = { action: "reschedule", instructions: "Retry." };
  serve({ ...SESSION, output: { create: [], edit: [], answer } }, NO_SPEC);
  const released: unknown[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/release", async ({ request, response }) => {
      released.push(await request.json());
      return response(200).json({} as never);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const field = await screen.findByRole("textbox", { name: /Instructions for the next run/ });
  fireEvent.change(field, { target: { value: "Retry with the new key." } });
  fireEvent.click(screen.getByRole("button", { name: "Reschedule" }));

  await vi.waitFor(() => {
    expect(released).toEqual([{ instructions: "Retry with the new key." }]);
  });
  expect(await screen.findByRole("listitem", { name: "Answered" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull(); // nothing to commit
});

test("the planner's Drop drops the task from its chat", async () => {
  serve({ ...SESSION, output: { create: [], edit: [], answer: { action: "drop" } } }, NO_SPEC);
  const dropped: unknown[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/drop", async ({ request, response }) => {
      dropped.push(await request.json());
      return response(200).json({} as never);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Drop" }));

  await vi.waitFor(() => {
    expect(dropped).toEqual([{ note: "", chat: true }]);
  });
});

const field = () => screen.findByRole("textbox", { name: /Instructions for the next run/ });

test("an answer the planner proposes after an edit replaces the edit", async () => {
  const propose = (instructions: string) => {
    const answer = { action: "reschedule", instructions };
    serve({ ...SESSION, output: { create: [], edit: [], answer } }, NO_SPEC);
  };
  propose("Retry.");
  const { client } = renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  fireEvent.change(await field(), { target: { value: "Retry twice." } });
  expect(await field()).toHaveValue("Retry twice.");

  propose("Retry with a longer timeout.");
  await act(() => client.invalidateQueries({ queryKey: ["runs", "session"] }));

  await expect.poll(async () => (await field()).textContent).toBe("Retry with a longer timeout.");
});

test("Commit plan waits while the edited instructions of its answer are not stored", async () => {
  const answer = { action: "reschedule", instructions: "Retry." };
  serve({ ...COMPLETE, output: { ...PROPOSAL, subject: "goes_on", answer } }, NO_SPEC);
  server.use(
    http.untyped.put("/api/v1/runs/:runId/session/output", () =>
      HttpResponse.json({ detail: "the run is not waiting" }, { status: 409 }),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  const commit = () => screen.getByRole("button", { name: /Commit plan/ });
  const input = await field();
  expect(commit()).toBeEnabled();

  fireEvent.change(input, { target: { value: "x".repeat(LIMITS.ReleaseIn.instructions + 1) } });
  expect(commit()).toBeDisabled(); // too long: never stored
  fireEvent.change(input, { target: { value: "Retry twice." } });
  fireEvent.blur(input);

  expect(await screen.findByText(/Could not store the edit: the run is not waiting/)).toBeVisible();
  expect(commit()).toBeDisabled();
  fireEvent.change(input, { target: { value: "Retry." } }); // the plan's own again
  expect(commit()).toBeEnabled();
});
