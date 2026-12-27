import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";
import { PlanningChat } from "@/routes/plan";
import { COMPLETE, KEY, PROPOSAL, RUN, SESSION, serve } from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// How a chat on a task ends (docs/spec/planning-sessions.md): with an answer the person sends in one click, through
// the routes the task's card uses, or with a plan whose button reads Update task when it only updates the chat's task.

const NO_SPEC = runDetail({ ...RUN, steps: [] }); // the session changed no spec file

test("a plan that only updates the chat's own task commits with Update task", async () => {
  const update = { create: [], edit: [{ key: KEY, ready: true }], subject: "updated" };
  serve({ ...COMPLETE, output: update }, NO_SPEC);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByRole("button", { name: /Update task/ })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull();
});

/** The answer's field, opened with Edit when the panel shows the text. */
async function field() {
  const name = /Instructions for the next run/;
  if (!screen.queryByRole("textbox", { name })) {
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  }
  return screen.findByRole("textbox", { name });
}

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

  const input = await field();
  fireEvent.change(input, { target: { value: "Retry with the new key." } });
  fireEvent.click(screen.getByRole("button", { name: "Reschedule" }));

  await waitFor(() => {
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

  await waitFor(() => {
    expect(dropped).toEqual([{ note: "", chat: true }]);
  });
});

test("an edited answer outlives the planner's next one, until Use the agent's version", async () => {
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

  expect(await field()).toHaveValue("Retry twice.");
  fireEvent.click(screen.getByRole("button", { name: "Use the agent's version" }));
  expect(await screen.findByText("Retry with a longer timeout.")).toBeVisible();
});

test("the field that comes back once the planner has replied takes no focus", async () => {
  const output = { create: [], edit: [], answer: { action: "reschedule", instructions: "Retry." } };
  serve({ ...SESSION, output }, NO_SPEC);
  const { client } = renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  expect(await field()).toHaveFocus(); // Edit's
  const composer = screen.getByRole("textbox", { name: "Message" });
  composer.focus();
  const answer = { name: /Instructions for the next run/ };

  serve({ ...SESSION, state: "thinking", output }, NO_SPEC);
  await act(() => client.invalidateQueries({ queryKey: ["runs", "session"] }));
  await waitFor(() => {
    expect(screen.queryByRole("textbox", answer)).toBeNull();
  });
  serve({ ...SESSION, output }, NO_SPEC);
  await act(() => client.invalidateQueries({ queryKey: ["runs", "session"] }));

  expect(await screen.findByRole("textbox", answer)).not.toHaveFocus();
  expect(composer).toHaveFocus();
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
