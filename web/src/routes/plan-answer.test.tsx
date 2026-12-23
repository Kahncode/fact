import { fireEvent, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { PlanningChat } from "@/routes/plan";
import { COMPLETE, KEY, RUN, SESSION, serve } from "@/routes/plan.fixtures";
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
