import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { EditCard } from "@/components/plan/edit-card";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import type { TaskEdit } from "@/lib/proposal";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function renderEdit(edit: Partial<TaskEdit>, task: Partial<typeof HELD>) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...HELD, ...task }),
    ),
  );
  const nothing = () => undefined;
  renderWithRouter(
    <EditCard
      project="acme"
      edit={{ key: HELD.key, ...edit }}
      depth={0}
      editable
      pending={false}
      onChange={nothing}
      onRemove={nothing}
      onAsk={nothing}
    />,
  );
}

test("an edit of a task labeled Fact:Ready shows it as ready", async () => {
  renderEdit({}, { labels: ["Fact:Ready"] });

  await screen.findByText(HELD.title); // the task is read
  expect(screen.getByRole("button", { name: "Ready" })).toHaveAttribute("aria-pressed", "true");
});

test("a changed body counts its lines on the Details row, which opens on both versions", async () => {
  renderEdit({ body: "goal\nnew\nmore" }, { body: "goal\nold" });

  const details = await screen.findByRole("button", { name: /Details.*\+2.*−1/ });
  expect(screen.queryByText("old")).not.toBeInTheDocument();
  fireEvent.click(details);
  for (const line of ["goal", "old", "new", "more"]) {
    expect(screen.getByText(line)).toBeVisible();
  }
});
