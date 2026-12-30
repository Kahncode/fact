import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { PlanningChat } from "@/routes/plan";
import { KEY, PROPOSAL, RUN, SESSION, TASK, output, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The tasks a plan closes, on the planning page (docs/spec/planning-sessions.md, Closing tasks).

test("a task to close shows its reason and its text, counts in Tasks, and Remove keeps it open", async () => {
  const drop = { key: "gh:acme/app#4", action: "drop", reason: "Repeats the export." };
  const done = { key: "gh:acme/app#5", action: "done", reason: "Shipped in v2." };
  const { edits } = serve({ ...SESSION, output: { ...PROPOSAL, close: [drop, done] } });
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ params, response }) => {
      const title = params.key === drop.key ? "Export items twice" : TASK.title;
      return response(200).json({ ...TASK, runs: [RUN], title, body: `The text of ${title}.` });
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const dropped = await screen.findByRole("listitem", { name: "Export items twice" });
  expect(screen.getByRole("button", { name: "Tasks 4" })).toBeInTheDocument();
  expect(within(dropped).getByText("drop")).toBeInTheDocument();
  expect(dropped).toHaveTextContent(drop.reason);
  expect(within(dropped).queryByRole("button", { name: "Ready" })).not.toBeInTheDocument();
  fireEvent.click(within(dropped).getByRole("button", { name: "Details" }));
  expect(within(dropped).getByText("The text of Export items twice.")).toBeInTheDocument();
  expect(within(dropped).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  fireEvent.click(within(dropped).getByRole("button", { name: "Ask the planner about this" }));
  expect(screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message" }).value).toContain(
    drop.key,
  );
  fireEvent.click(within(dropped).getByRole("button", { name: "More actions" }));
  fireEvent.click(await screen.findByRole("button", { name: "Remove" }));

  await waitFor(() => {
    expect(edits).toEqual([{ ...PROPOSAL, close: [done] }]);
  });
});

test("once committed, a dropped task's card says so", async () => {
  const close = [{ key: "gh:acme/app#4", action: "drop", reason: "Repeats the export." }];
  const ended = {
    ...RUN,
    status: "finished" as const,
    outcome: "succeeded" as const,
    outputs: [
      output("proposal", { create: [], edit: [], close }),
      output("tasks", { created: {}, edited: [], closed: ["gh:acme/app#4"] }),
    ],
  };
  serve(SESSION, ended);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByText("dropped")).toBeInTheDocument();
});
