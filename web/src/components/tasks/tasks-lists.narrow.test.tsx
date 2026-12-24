import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { FinishedView } from "@/components/tasks/finished-tasks";
import { ScheduledTasks } from "@/components/tasks/tasks-scheduled";
import { NARROW_QUERY } from "@/lib/narrow";
import { task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Tasks tab's Finished and Scheduled views on a narrow window (docs/design/patterns.md, The narrow layout: A table
// is a list). The Queue and All tasks are in `e2e/tasks.spec.ts`, whose seed has no closed or scheduled task.

beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const TOTALS = {
  runs: 3,
  machine_seconds: 6720,
  human_wait_seconds: 0,
  cost_usd: "9.40",
  cost_unknown_steps: 1,
};

function serve(row: ReturnType<typeof task>) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([row])),
    ),
    http.get("/api/v1/projects/{project}/tracker", ({ response }) =>
      response(200).json({ task_source_type: "github", tasks_url: null, search_url: null }),
    ),
  );
}

async function onlyItem(list: string) {
  return within(await screen.findByRole("list", { name: list })).getByRole("listitem");
}

test("a finished task's item says how and when it closed and its runs, never its type", async () => {
  serve(
    task({
      title: "Faster imports",
      priority: "high",
      state: "closed",
      close_reason: "completed",
      closed_at: "2026-11-29T09:00:00Z",
      queue: null,
      position: null,
      totals: TOTALS,
    }),
  );
  renderWithRouter(
    <FinishedView project="acme" search={{ view: "finished" }} onSearchChange={() => undefined} />,
  );

  const item = await onlyItem("Finished");
  expect(within(item).getByRole("link", { name: "Faster imports" })).toBeInTheDocument();
  expect(item).toHaveTextContent(/Done#1high.*3 runs, 1h 52m, \$9\.40\+\?$/);
  expect(item.querySelector("time")).toHaveAttribute("dateTime", "2026-11-29T09:00:00.000Z");
  expect(item).not.toHaveTextContent("feature");
});

test("a scheduled task's item says when it fires, and its last run is a link of its own", async () => {
  serve(
    task({
      key: "fact:acme/dead-links",
      title: "Check dead links",
      url: null,
      queue: "next",
      position: 2,
      totals: TOTALS,
      schedule: {
        cron: "0 2 * * *",
        next_fire: "2026-11-30T02:00:00Z",
        next_fire_from: "temporal",
        file: ".fact/schedules/dead-links.yaml",
        file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/dead-links.yaml",
      },
      last_run: {
        id: "r9",
        status: "finished",
        outcome: "failed",
        created_at: "2026-11-29T02:00:00Z",
      },
    }),
  );
  renderWithRouter(<ScheduledTasks project="acme" />);

  const item = await onlyItem("Scheduled tasks");
  expect(item).toHaveTextContent(/Ready·#2 in queueacme\/dead-links.*due nowAt 02:00 \(UTC\)/);
  expect(item).toHaveTextContent("3 runs, 1h 52m, $9.40+?");
  expect(within(item).getByRole("link", { name: "last run failed" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/r9",
  );
});
