import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { step, task, taskPage } from "@/test/fixtures";
import { serveOutput } from "@/test/output";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A report step that created two tasks (one the mirror no longer has) edited one and closed one.

const FILED = step({
  stage_id: "report",
  outputs: {
    summary: "the report",
    tasks: {
      created: ["gh:acme/widget#9", "gh:acme/widget#10"],
      edited: ["gh:acme/widget#3"],
      closed: ["gh:acme/widget#4"],
    },
  },
});

function show(shown: Schemas["StepOut"]) {
  server.use(serveOutput("transcript", []).handler, serveOutput("log", []).handler);
  renderWithRouter(<StepOutput step={shown} project="widget" />);
}

// a report's agent step, and the follow-ups step any workflow ends with
test.each(["agent", "shell"] as const)(
  "an %s step's Tasks tab lists the tasks it created, edited and closed, apart",
  async (executor) => {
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
            task({ key: "gh:acme/widget#4", title: "Repeat the widget route", url: null }),
          ]),
        ),
      ),
    );
    show({ ...FILED, executor });
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));

    const created = await screen.findByRole("group", { name: "Created" });
    const title = await within(created).findByRole("link", {
      name: "Drop the unused types module",
    });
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
    const closed = screen.getByRole("group", { name: "Closed" });
    expect(
      within(closed).getByRole("link", { name: "Repeat the widget route" }),
    ).toBeInTheDocument();
  },
);

test("a step that filed no task has no Tasks tab", async () => {
  show(step({ outputs: { summary: "done" } }));

  expect(await screen.findByRole("tab", { name: "Output" })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "Tasks" })).not.toBeInTheDocument();
});
