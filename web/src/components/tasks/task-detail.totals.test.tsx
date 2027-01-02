import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskDetail } from "@/components/tasks/task-detail";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import { taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("a task's row, header and sidebar show its runs' machine time, not the days they waited, and the unknown costs apart", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
  );
  const totals = {
    runs: 3,
    machine_seconds: 185,
    human_wait_seconds: 259_200,
    cost_usd: "2.5",
    cost_unknown_steps: 2,
  };
  // 3 days from start to end, 3m 05s of them at work
  const runs = [
    { started_at: "2026-05-01T10:00:00Z", ended_at: "2026-05-04T10:03:05Z" },
  ] as unknown as Schemas["TaskDetail"]["runs"];
  renderWithRouter(
    <>
      <div data-testid="row">
        <RunTotalsCell totals={totals} />
      </div>
      <TaskDetail project="acme" task={{ ...HELD, state: "closed", totals, runs }} />
    </>,
  );

  expect(await screen.findByLabelText("Run totals")).toHaveTextContent(
    "Runs3Run time3m 05s · waiting for you 3d 0hCost$2.50 +2 unknown",
  );
  expect(screen.getByTestId("row")).toHaveTextContent("3 runs3m 05s$2.50+?");
  expect(screen.getByRole("group", { name: "Run time" })).toHaveTextContent("3m 05s");
});
