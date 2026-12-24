import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepTasks } from "@/components/run/step-tasks";
import { step, task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A report step that created two tasks (one the mirror no longer has) and edited one.

const FILED = step({
  stage_id: "report",
  outputs: {
    summary: "the report",
    tasks: { created: ["gh:acme/widget#9", "gh:acme/widget#10"], edited: ["gh:acme/widget#3"] },
  },
});

test("lists the tasks a step created and edited, apart, each linking to its page and its tracker", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(
        taskPage([
          task({
            key: "gh:acme/widget#9",
            title: "Drop the unused types module",
            url: "https://github.com/acme/widget/issues/9",
          }),
          task({ key: "gh:acme/widget#3", title: "Document the widget route", url: null }),
        ]),
      ),
    ),
  );
  renderWithRouter(<StepTasks step={FILED} project="widget" />);

  const created = await screen.findByRole("group", { name: "Created" });
  const title = await within(created).findByRole("link", { name: "Drop the unused types module" });
  expect(title).toHaveAttribute("href", "/projects/widget/tasks/gh%3Aacme%2Fwidget%239");
  expect(
    within(created).getByRole("link", { name: "Open gh:acme/widget#9 in the task tracker" }),
  ).toHaveAttribute("href", "https://github.com/acme/widget/issues/9");
  // the mirror no longer has #10: its key stands for its title
  expect(within(created).getByRole("link", { name: "gh:acme/widget#10" })).toBeInTheDocument();

  const edited = screen.getByRole("group", { name: "Edited" });
  expect(
    within(edited).getByRole("link", { name: "Document the widget route" }),
  ).toBeInTheDocument();
  expect(within(edited).queryByText("Drop the unused types module")).not.toBeInTheDocument();
});

test("shows nothing for a step that filed no task", async () => {
  renderWithRouter(
    <>
      <p>panel</p>
      <StepTasks step={step({ outputs: { summary: "done" } })} project="widget" />
    </>,
  );
  await screen.findByText("panel");
  expect(screen.queryByRole("heading", { name: /Tasks/ })).not.toBeInTheDocument();
});
