import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { EditCard } from "@/components/plan/edit-card";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("an edit of a task labeled Fact:Ready shows it as ready", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...HELD, labels: ["Fact:Ready"] }),
    ),
  );
  const nothing = () => undefined;
  renderWithRouter(
    <EditCard
      project="acme"
      edit={{ key: HELD.key }}
      depth={0}
      editable
      pending={false}
      onChange={nothing}
      onRemove={nothing}
      onAsk={nothing}
    />,
  );

  await screen.findByText(HELD.title); // the task is read
  expect(screen.getByRole("button", { name: "Ready" })).toHaveAttribute("aria-pressed", "true");
});
